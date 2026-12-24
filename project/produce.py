#!/usr/bin/env python3
"""Make a video from a prompt: any kind, with or without the creator on camera.

One prompt in, with whatever the creator has: a script, recordings, images or
clips, music. An editable project out, built from a storyboard the creator
approved. A coding agent (Claude Code, ...) is the editor, as in a first cut's
agent mode; each stage writes a request for it and checks what it writes back.

    python -m project.produce <folder> --prepare "<prompt>" [--script FILE]
           [--footage VIDEO ...] [--asset FILE ...] [--music FILE ...] [--look LUT ...]
        -> brief_request.md; the agent writes brief.json
    python -m project.produce <folder> --brief
        -> checks it, each fact's quote on its page (research.py); the creator confirms it
    python -m project.produce <folder> --storyboard
        -> storyboard_request.md; the agent writes storyboard.json, the creator confirms it
    python -m project.produce <folder> --reference VIDEO, then --concepts, then --concept ID [--sample SECONDS]
        -> instead: a storyboard made like a reference video, through Agent Video (reference.py)
    python -m project.produce <folder> --build [--open]
        -> voiceover, graphics, stills as clips -> IR -> OpenShot project

The project has the picture on the main track (V1), titles and compositions
on Graphics, captions on Captions (fixed text, or what is said popping in word
by word), then Voice and Music as audio tracks. A storyboard's look grades the
picture - the main track and B-roll, not graphics or captions - as a LUT
effect on each clip. It is an ordinary Frameflow project afterwards: edit it by
hand, or with project.edit.
"""
import argparse
import functools
import hashlib
import json
import math
import re
import sys
from pathlib import Path

from project import (beats, broll, captions, direction, eyes, first_cut, generate, hyperframes, look, openshot_build,
                     motion, preview, projects, reference, reframe, render, research, run_record, vad, voiceover)
from project.cutpoints import frame_align, kept_pieces, place_in_pause, trim_edges
from project.editor_agent import MIN_AUDIBLE_SECONDS
from project.editors import DEFAULT, EDITORS
from project.eyes import stamp
from project.media import IMAGE_SUFFIXES, MediaError, analyze, level_db, loudness, probe, still_to_clip
from project.openshot_template import ProfileError
from project.transcribe import TranscriptionError
from project.transitions import TransitionError, clips as transition_clips, library as transitions
from project.type_library import TypeLibraryError, clips, styles
from project.validate import IR_SCHEMA_VERSION, ValidationError, load_schema, validate
from project.verify_cuts import VerificationError, tokenize, verify_joins

INPUTS_FILE = "inputs.json"
BRIEF_FILE = "brief.json"
BRIEF_REQUEST = "brief_request.md"
STORYBOARD_FILE = "storyboard.json"
STORYBOARD_REQUEST = "storyboard_request.md"
MOMENTS_FILE = "moments.json"   # a clip's moments, kept with its study in eyes/<clip>/
IR_FILE = "project.ir.json"
REPORT_FILE = "build_report.json"       # what the last build found, for an app to read
LOOK_DIR = "look"       # the look step: a sheet of the built video, its request and the agent's look.json

SIZES = {"16:9": (1920, 1080), "9:16": (1080, 1920), "1:1": (1080, 1080)}
# Under narration, a visual's own sound is turned down this far: inaudible, but
# still a level OpenShot and Frameflow read back (a true mute is not one yet).
UNDER_NARRATION_DB = -60.0
VOICE_LEAD_SECONDS = 0.15
VOICE_TAIL_SECONDS = 0.35
CARD_SECONDS = 3.0      # how long a product card or lower third stays up, unless the storyboard says
BROLL_SECONDS = 3.0     # how long a cutaway to B-roll lasts, unless the storyboard says
MAX_SCENES = 30         # a long video is asked to fit in about this many scenes
QUICK_SCENE_SECONDS = 3.0   # at or under this a scene is a quick cut, so a short video is not asked for longer ones


class ProduceError(Exception):
    pass


def scene_seconds(target_seconds: float) -> float | None:
    """How long a scene averages if the video fits in MAX_SCENES, or None when that is still a quick cut."""
    seconds = target_seconds / MAX_SCENES
    return seconds if seconds > QUICK_SCENE_SECONDS else None


def _read(folder: Path, name: str, kind: str | None = None) -> dict:
    path = folder / name
    if not path.exists():
        raise ProduceError(f"no {name} in {folder}; write it first")
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ProduceError(f"{path} is not valid JSON: {e}") from e
    if kind:
        try:
            validate(document, kind)
        except ValidationError as e:
            raise ProduceError(f"{path} needs fixing: {e}") from e
    return document


def _schema(kind: str) -> str:
    schema = load_schema(kind)
    for key in ("$schema", "$id"):
        schema.pop(key, None)
    return json.dumps(schema, indent=2)


# --- prepare -------------------------------------------------------------------------


def asset_entry(path: Path) -> dict:
    """One of the creator's images or clips, as inputs.json records it."""
    path = path.resolve()
    if path.suffix.lower() in IMAGE_SUFFIXES:
        return {"path": path.as_posix(), "kind": "image"}
    info = analyze(path)
    width, height = (info.height, info.width) if abs(info.rotation) % 180 == 90 else (info.width, info.height)
    return {"path": path.as_posix(), "kind": "clip", "duration": info.duration_seconds,
            "size": f"{width}x{height}"}     # as it plays: a phone clip stored on its side is upright


def _prepared_recordings(folder: Path) -> dict[str, dict]:
    """The recordings last prepared in this folder whose transcript and timing are still there, by their stamp."""
    try:
        previous = json.loads((folder / INPUTS_FILE).read_text(encoding="utf-8"))
        return {json.dumps(f["stamp"], sort_keys=True): f for f in previous.get("footage", [])
                if f.get("stamp") and all((folder / f["folder"] / name).is_file()
                                          for name in (first_cut.TRANSCRIPT_FILE, first_cut.TIMING_FILE))}
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return {}       # none prepared yet, or a file this build cannot read: prepare everything


def prepare(folder: Path, prompt: str, script: Path | None, footage: list[Path],
            assets: list[Path], music: list[Path], language: str = "auto", looks: list[Path] = (),
            project: str | None = None) -> Path:
    if project is not None:
        projects.load(project)      # an unknown project is refused before anything is made
    for path in looks:      # before the footage, whose transcription takes minutes
        text = path.read_text(encoding="utf-8", errors="replace") if path.suffix.lower() == ".cube" else ""
        # OpenShot's Color Map reads both kinds of .cube (checked through its engine).
        if not any(f"LUT_{n}D_SIZE" in text for n in "13"):
            raise ProduceError(f"{path} is not a LUT: a look is a .cube file, as colour grading apps export them")
    folder.mkdir(parents=True, exist_ok=True)
    inputs = {"prompt": prompt, "script": script.read_text(encoding="utf-8") if script else None,
              "footage": [], "assets": [], "music": [],
              "looks": [{"path": path.resolve().as_posix()} for path in looks]}
    if project is not None:
        inputs["project"] = project
    measured: dict[Path, list[dict] | None] = {}       # each recording's speech, measured once with its transcript
    before = _prepared_recordings(folder)
    for video in footage:
        # Each recording is transcribed exactly as for a first cut, into its own folder.
        out, given = folder / "footage" / video.stem, stamp(video)     # as it was before it was transcribed
        kept = before.get(json.dumps(given, sort_keys=True))
        if kept is not None:    # unchanged since it was last prepared here: its transcript stands
            transcript = json.loads((folder / kept["folder"] / first_cut.TRANSCRIPT_FILE).read_text(encoding="utf-8"))
            measured[video] = transcript.get("speech")
            inputs["footage"].append(kept)
            continue
        transcript = first_cut.prepare(video.resolve(), out, language)
        measured[video] = transcript.get("speech")
        inputs["footage"].append({"name": video.name, "source": transcript["source"],
                                  "duration": analyze(transcript["source"]).duration_seconds,
                                  "folder": out.relative_to(folder).as_posix(), "stamp": given})
    for path in assets:
        inputs["assets"].append(asset_entry(path))
    for path in music:
        inputs["music"].append({"path": path.resolve().as_posix(),
                                "duration": float(probe(path)["format"]["duration"])})
    # The agent's eyes: each video clip studied once, recording or not, for the agent to look at.
    clips = [(video, f) for video, f in zip(footage, inputs["footage"])] + \
            [(Path(a["path"]), a) for a in inputs["assets"] if a["kind"] == "clip"]
    taken: set[str] = set()
    for video, entry in clips:
        name, n = f"eyes/{video.stem}", 1
        while name in taken:
            n += 1
            name = f"eyes/{video.stem}-{n}"
        taken.add(name)
        first_cut._step(f"Looking at {video.name}")
        studied = folder / name / eyes.STUDY
        if studied.is_file() and json.loads(studied.read_text(encoding="utf-8")).get("stamp") != stamp(video):
            (folder / name / MOMENTS_FILE).unlink(missing_ok=True)      # the moments of the clip as it was
        eyes.study(video, folder / name, speech=measured.get(video))
        entry["eyes"] = name
    first_cut._write_json(folder / INPUTS_FILE, inputs)
    if clips:
        return shots_request(folder, inputs)
    (folder / BRIEF_REQUEST).write_text(brief_request(folder, inputs), encoding="utf-8")
    return folder / BRIEF_REQUEST


def _clips(inputs: dict) -> list[tuple[str, str]]:
    """(file name, eyes folder) of each studied clip."""
    return ([(f["name"], f["eyes"]) for f in inputs["footage"] if "eyes" in f]
            + [(Path(a["path"]).name, a["eyes"]) for a in inputs["assets"] if "eyes" in a])


def _shot_lines(folder: Path, name: str, eyes_folder: str) -> list[str]:
    study = json.loads((folder / eyes_folder / eyes.STUDY).read_text(encoding="utf-8"))
    kept = folder / eyes_folder / MOMENTS_FILE
    moments = json.loads(kept.read_text(encoding="utf-8"))["moments"] if kept.is_file() else None
    return eyes.shot_lines(name, study, moments)


def shots_request(folder: Path, inputs: dict) -> Path:
    """The request for the clips' moments: what the agent sees in each clip's sheet."""
    todo, done = [], []
    for name, eyes_folder in _clips(inputs):
        if (folder / eyes_folder / MOMENTS_FILE).is_file():
            done.append(name)
            continue
        study = json.loads((folder / eyes_folder / eyes.STUDY).read_text(encoding="utf-8"))
        cut_at = ", ".join(f"{c:.1f}" for c in study["cuts"][:12])
        cuts = f"cuts at {cut_at} s" if cut_at else "no cuts"
        todo.append(f"- `{name}` ({study['source']}): {study['duration']:.1f} s; {cuts}; "
                    f"speech {study['speech_seconds']:.1f} s; "
                    f"{', '.join(eyes.flags(study['samples'], 0, study['duration'])) or 'sharp'}. "
                    f"Its sheet: `{(folder / eyes_folder / study['sheet']).as_posix()}` "
                    f"(a frame every {study['step']:g} s, each with its time)")
    path = folder / "eyes" / "shots_request.md"
    answer = (folder / "eyes" / "moments.json").as_posix()
    path.write_text(f"""# What is in the clips

Frameflow studied each of the creator's clips: where it cuts, a sheet of its frames with each frame's time on it, how
sharp and bright each frame is, and where someone speaks. Look at each sheet and write what you see as the clip's
moments. The brief and the storyboard then choose real moments by their times.

## The clips

{chr(10).join(todo) or "- (none left to describe)"}
{("Already described: " + ", ".join(f"`{n}`" for n in done) + ".") if done else ""}

## How

- Open each sheet. Split its clip into moments at its cuts and wherever what is seen changes: a turn, a gesture,
  something held up to the camera, a new angle. Moments go in order, without overlapping, inside the clip.
- Where a sheet is too coarse to see when something happens, take a closer look, four frames a second:
  `python -m project.eyes sheet "<the clip's path>" --from S --to E --out "{(folder / "eyes").as_posix()}/closer-S-E.jpg"`
- Each moment has `start` and `end` (seconds into the clip), `what` (what is seen, in a sentence), `framing`
  (`close`, `medium` or `wide`), `subject` (who or what is in focus) and, if it helps, `notes` (what happens).
- Write `{answer}` matching the schema below, with one entry per clip you described, named by its file name. Then run:

  ```
  python -m project.produce "{folder.as_posix()}" --shots
  ```

## Schema

```json
{_schema("moments")}
```
""", encoding="utf-8")
    return path


def check_moments(folder: Path, answer: dict, inputs: dict) -> list[str]:
    """What is wrong with the agent's moments: a clip the video does not have, or moments outside a clip."""
    by_name, problems = dict(_clips(inputs)), []
    for c in answer["clips"]:
        if c["clip"] not in by_name:
            problems.append(f"{c['clip']} is not one of this video's clips: {', '.join(by_name) or 'none'}")
            continue
        study = json.loads((folder / by_name[c["clip"]] / eyes.STUDY).read_text(encoding="utf-8"))
        problems += eyes.moment_problems(c["clip"], c["moments"], study["duration"])
    return problems


def shots(folder: Path) -> Path:
    """Check the agent's moments, keep each clip's with its study, and write the brief's request."""
    inputs = _read(folder, INPUTS_FILE)
    by_name = dict(_clips(inputs))
    if (folder / "eyes" / "moments.json").is_file():
        answer = _read(folder, "eyes/moments.json", "moments")
        problems = check_moments(folder, answer, inputs)
        if problems:
            raise ProduceError(f"{folder / 'eyes' / 'moments.json'} needs fixing:\n"
                               + "\n".join(f"  {p}" for p in problems))
        for c in answer["clips"]:
            first_cut._write_json(folder / by_name[c["clip"]] / MOMENTS_FILE, {"moments": c["moments"]})
    (folder / BRIEF_REQUEST).write_text(brief_request(folder, inputs), encoding="utf-8")
    return folder / BRIEF_REQUEST


def _inventory(inputs: dict, folder: Path | None = None) -> str:
    """What the creator provided, with each studied clip's shot list under it when the folder is given."""
    def shot_list(entry: dict, name: str) -> list[str]:
        return ([f"  {line}" for line in _shot_lines(folder, name, entry["eyes"])]
                if folder is not None and "eyes" in entry else [])

    lines = []
    for f in inputs["footage"]:
        lines.append(f"- recording `{f['name']}`, {f['duration']:.1f}s (transcript in `{f['folder']}/`)")
        lines += shot_list(f, f["name"])
    for a in inputs["assets"]:
        detail = "image" if a["kind"] == "image" else f"clip, {a['duration']:.1f}s, {a['size']}"
        lines.append(f"- asset `{a['path']}` ({detail})")
        lines += shot_list(a, Path(a["path"]).name)
    for m in inputs["music"]:
        lines.append(f"- music `{m['path']}`, {m['duration']:.1f}s")
    for look in inputs.get("looks", []):
        lines.append(f"- look `{look['path']}` (a LUT)")
    if inputs["script"]:
        lines.append("- a script (below)")
    return "\n".join(lines) or "- nothing: the video is made from titles, graphics and a voiceover"


def brief_request(folder: Path, inputs: dict, can_search: bool = True) -> str:
    script = f"\n## The creator's script\n\n{inputs['script']}\n" if inputs["script"] else ""
    # A thinker that cannot look things up must not state facts from memory.
    no_search = ("- No web search here: put each needed fact in `open_questions` instead, as an entry that begins "
                 "`Needed fact: ` and says what the video needs to state, for the creator to give its page and the "
                 "words on it.\n" if not can_search else "")
    return f"""# Brief

Work out what the creator wants and write it to `{(folder / BRIEF_FILE).as_posix()}`, matching the schema below.

## The creator's prompt

{inputs['prompt']}

## What they provided

{_inventory(inputs, folder)}
{script}
## How

- Pick the aspect from where it will be posted: 9:16 for Reels, Shorts and TikTok; 16:9 for YouTube and pitches; 1:1 for square feeds.
- Set `mode` to what success is for the viewer: one of stop, show, persuade, teach, tell, as `creative/modes.md` describes them.
- If something essential is missing - who it is for, the product's name, the call to action - put it in `open_questions` rather than guessing.
- If the creator has a skill library, name the skills this video should use in `skills`, with why.
- For a pitch, or whenever the video will state facts about the world - numbers, dates, prices, who did what - research them with your web tools and put each in `facts`: the claim as the video will use it, who says it (`source`, as the narration would name them), the page (`url`), and the words on that page that support it (`quote`), at least four, copied exactly as the page has them rather than from a summary of it. Prefer the original - the report, the company's own page - over an article about it. State nothing from memory: a fact you cannot find stays out, or goes in `open_questions` as an entry that begins `Needed fact: `. What the creator told you about their own product needs no source.
{no_search}- Then run `python -m project.produce "{folder.as_posix()}" --brief`. It checks the brief and opens every source to look for its quote; fix what it reports.
- Then show the creator the brief in plain words, with any open questions, and each fact with its source and link, marking those Frameflow could not open for them to check. Wait for them to confirm before running:

  ```
  python -m project.produce "{folder.as_posix()}" --storyboard
  ```

## Brief schema

```json
{_schema("brief")}
```
"""


def check_brief(folder: Path) -> list[str]:
    """Check brief.json, every fact's quote looked for on its page. A line for the creator on each fact;
    ProduceError with what to fix."""
    brief = _read(folder, BRIEF_FILE, "brief")
    problems, lines = research.check(brief.get("facts", []))
    if problems:
        raise ProduceError(f"{folder / BRIEF_FILE} needs fixing:\n" + "\n".join(f"  {p}" for p in problems))
    return lines


# --- storyboard ----------------------------------------------------------------------


def _openshot_looks() -> list[dict]:
    """The LUTs OpenShot ships with (CC0, from freshluts.com), in its folders by kind."""
    install = openshot_build.install_dir()
    return [{"path": p.as_posix()} for p in sorted((install / "colors").glob("*/*.cube"))] if install else []


def _looks(inputs: dict) -> list[dict]:
    """Every LUT a storyboard may name; the creator's first, so their own wins a shared file name."""
    return inputs.get("looks", []) + _openshot_looks()


def _confirmed_brief(folder: Path) -> dict:
    """The brief, refused while it has open questions or a fact its source does not bear out."""
    brief = _read(folder, BRIEF_FILE, "brief")
    if brief.get("open_questions"):
        raise ProduceError("the brief still has open questions; ask the creator, update brief.json "
                           "and remove them:\n" + "\n".join(f"  - {q}" for q in brief["open_questions"]))
    check_brief(folder)         # again, in case the brief changed after it was checked
    return brief


def reference_session(folder: Path, video: Path) -> Path:
    """Have Agent Video measure a video to make this one like, against the creator's prepared media;
    the request the agent answers next (see reference.py)."""
    return reference.prepare(folder, video, _read(folder, INPUTS_FILE), _confirmed_brief(folder))


def use_concept(folder: Path, concept: str, sample: float | None = None) -> Path:
    """Make the chosen concept - or its opening `sample` seconds - the storyboard, checked as any is."""
    inputs = _read(folder, INPUTS_FILE)
    board = reference.export(folder, concept, sample)
    try:
        validate(board, "storyboard")
    except ValidationError as e:
        raise ProduceError(f"concept {concept!r} is not a storyboard Frameflow can build: {e}") from e
    problems = check_storyboard(board, inputs)
    if problems:
        raise ProduceError(f"concept {concept!r} needs fixing:\n" + "\n".join(f"  {p}" for p in problems))
    first_cut._write_json(folder / STORYBOARD_FILE, board)
    return folder / STORYBOARD_FILE


def _project_kit(inputs: dict) -> Path | None:
    """The brand kit of the video's project, when it has one; a project that is gone is named, not a traceback."""
    if inputs.get("project") is None:
        return None
    try:
        projects.load(inputs["project"])
    except projects.ProjectError as e:
        raise ProduceError(str(e)) from None
    return projects.brand_file(inputs["project"])


def storyboard_request(folder: Path, brief: dict | None = None) -> Path:
    """The storyboard's request, from brief.json once confirmed, or from a plan draft its caller has checked."""
    inputs = _read(folder, INPUTS_FILE)
    brief = _confirmed_brief(folder) if brief is None else brief
    with hyperframes.kit_file(_project_kit(inputs)):
        return _storyboard_request(folder, brief, inputs)


def _storyboard_request(folder: Path, brief: dict, inputs: dict) -> Path:
    parts = [f"""# Storyboard

Write the video scene by scene to `{(folder / STORYBOARD_FILE).as_posix()}`, matching the schema below.

## The brief

```json
{json.dumps(brief, indent=2, ensure_ascii=False)}
```

## What the creator provided

{_inventory(inputs, folder)}
"""]
    if inputs["script"]:
        parts.append(f"## The creator's script\n\nUse it as written unless the brief says otherwise.\n\n{inputs['script']}\n")
    for f in inputs["footage"]:
        transcript = json.loads((folder / f["folder"] / first_cut.TRANSCRIPT_FILE).read_text(encoding="utf-8"))
        timing = json.loads((folder / f["folder"] / first_cut.TIMING_FILE).read_text(encoding="utf-8"))
        said = "\n".join(f"- {s['start']:.2f}-{s['end']:.2f}s: {s['text'].strip()}" for s in transcript["segments"])
        pauses = ", ".join(f"{p['start']:.2f}-{p['end']:.2f}" for p in timing["pauses"])
        parts.append(f"## Recording `{f['name']}`\n\nWhat is said, in source seconds:\n\n{said}\n\n"
                     f"Measured pauses (start and end footage spans inside these): {pauses or 'none'}\n")
    voices = voiceover.voices()
    kit = {k: v for k, v in hyperframes.brand().items() if v is not None}
    brand_note = (f"- Titles, cards and captions use the creator's brand kit, {json.dumps(kit, default=str)}. "
                  "Use its font, colours and logo in any composition you write too, with the font and logo "
                  "files copied into the composition's folder.\n" if hyperframes.BRAND_FILE.exists() else "")
    found = [(Path(m["path"]).name, beats.beats(m["path"])) for m in inputs["music"]]
    music_note = ("- When the video is cut to its music - a fashion or lifestyle reel, a product montage - set the "
                  "music's `cut_to_beat`: each cut then moves to the nearest beat, unless that would cut into a word "
                  "that is heard, the narration or the end of a clip. Make scenes a whole number of beats long: "
                  + "; ".join(f"`{name}` is at {beats.tempo(t):.0f} BPM, a beat every {60 / beats.tempo(t):.2f} s"
                              if len(t) > 1 else f"`{name}` has no steady beat" for name, t in found)
                  + ".\n" if found else "")
    shipped: dict[str, list[str]] = {}
    for look in _openshot_looks():
        path = Path(look["path"])
        shipped.setdefault(path.parent.name.replace("_", " "), []).append(f"`{path.name}`")
    choices = []
    if inputs.get("looks"):
        choices.append("one of the creator's own LUTs ("
                       + ", ".join(f"`{Path(look['path']).name}`" for look in inputs["looks"]) + ")")
    if shipped:
        choices.append("one of OpenShot's (" + "; ".join(f"{kind}: {', '.join(names)}"
                                                        for kind, names in shipped.items()) + ")")
    look_note = ("- When the video has a mood to set - a fashion or lifestyle reel, a product ad - give it a `look`, "
                 "a colour grade on its footage, images and clips (titles, cards and captions keep their colours): "
                 + ", or ".join(choices) + ". Leave it out to keep the picture as shot.\n" if choices else "")
    maker = generate.generator()
    generated_note = (f"- When nothing the creator provided shows what a scene needs, a `generated` visual makes a picture "
                      f"or a short clip from a description, with {maker.name}: about ${maker.prices['picture']:.2f} a "
                      f"picture and ${maker.prices['clip']:.2f} a clip. The build stops if the new ones would cost more "
                      f"than the video's cap, $0 unless the creator raises it with `--budget`; tell them what they would "
                      f"cost when you show the storyboard.\n" if maker else
                      "- Pictures and clips cannot be generated: no generator is set up, so leave `generated` visuals "
                      "out.\n")
    facts_note = ("- Facts about the world come only from the brief's `facts`, said no more strongly than their "
                  "quotes. Where a number carries the point, the narration names its source as the brief does "
                  "(\"Goldman Sachs expects ...\"); links stay in the brief.\n" if brief.get("facts") else "")
    each = scene_seconds(brief["target_seconds"])
    length_note = (f"- This video is long, so aim for about {MAX_SCENES} scenes at most, about {each:.0f}s each on "
                   "average: a scene is a whole point, one stretch of a recording that may hold several sentences, "
                   "not a single cut. Start and end it in pauses as usual; the build cuts the pauses inside it.\n"
                   if each else "")
    contract = direction.storyboard_section(folder)     # the chosen direction; nothing without one
    if contract:
        parts.append(contract)
    parts.append("## Type\n\nThe storyboard's `type` is one of these styles:\n\n" + "\n".join(
        f"- `{name}`: {style['description']} ({', '.join(style['tags'])})"
        for name, style in styles.load(inputs.get("project")).items())
        + "\n\nLeave `type` out for `frameflow`. Put a world's held title in `labels`. An overlay is for layouts.\n")
    parts.append("## Transitions\n\n" + "\n".join(
        f"- `{name}` ({entry['group']}, {entry['seconds']:g} s): {entry['description']} ({', '.join(entry['tags'])})"
        for name, entry in transitions.load(inputs.get("project")).items())
        + """

Every scene after the first says how it is cut to, in `transition`: `{"style": "cut"}`, or a style with optional \
`seconds`. A plain cut is right for nearly every cut. A crossfade is for time passing, a dip for a new chapter, a whip \
or a zoom for a burst of energy, light or texture for a world that has it. At most one cut in four is styled, with at \
most two kinds in a video. None goes where B-roll plays across the cut or a word is being said over it.
""")
    parts.append(f"""## How

- Open with a hook in the first two seconds, and end on the call to action from the brief.
- Keep the total near the brief's {brief['target_seconds']}s.
{length_note}- Narration is read by a voice on this machine: {', '.join(voices) or 'none installed'}. Write it to be heard: short sentences, no symbols.
{facts_note}- Use the creator's own footage and assets wherever they fit; a `title` scene or a HyperFrames `composition` covers what they did not provide.
{generated_note}{brand_note}{music_note}{look_note}- For a reel or a short, set `spoken_captions` to true unless the brief says otherwise: what is said pops in word by word. A scene's own `caption` replaces them for that scene.
- A scene over footage or a clip can carry `moves`: a `punch` in at a moment (`at`, words said or seconds, `zoom`, `until`), a slow `push` in or `pull` out (`zoom`, `from`, `to`; an image takes these two), and a speed `ramp` (`speed`, `from`, `to`) on a clip nobody talks in. Use them where the direction's Camera or Signature move asks, or where a moment earns it. Every scene showing footage, a clip or an image says its `moves`; an empty list holds it still. A slow push gives a still image or a held shot life, and a punch lands on the word that matters. The signature move may repeat; any other is rare, and never the same move on every cut. `caption_style` puts the scenes' own captions where a world sets its type: a `place` and a `size`.
- When a product is named over footage or an image, give that scene a `product` card (its name, price and a line under it) with `when` set to the words that name it. A `lower_third` introduces a person on camera.
- Over footage of the creator talking, cut away to their images and clips as `broll` where what is said matches what they show (look at each image); the recording keeps playing underneath.
- For a video of more than about 12 scenes, group the scenes into `sections`, its chapters: each a short title and the number of its first scene.
- For a layout that stays up the whole video - a tier list under the speaker, a banner, things popping up as they are said - write one HyperFrames composition and make it the storyboard's `overlay`: `split` where its panel starts (the spoken captions sit on that line), `footage_y` to move the speaker's picture up clear of it, and `moments` for the words its parts come up on. Its page loads `frameflow.js` and times everything from `window.FRAMEFLOW`.
- Then show the creator the storyboard - the script, and each scene in a line - and wait for them to confirm before running:

  ```
  python -m project.produce "{folder.as_posix()}" --build --open
  ```

## Storyboard schema

```json
{_schema("storyboard")}
```
""")
    path = folder / STORYBOARD_REQUEST
    path.write_text("\n".join(parts), encoding="utf-8")
    return path


# --- build ---------------------------------------------------------------------------


def _match(path: str, entries: list[dict], key: str) -> dict | None:
    """An input by its full path or its file name."""
    return next((e for e in entries if Path(e[key]).as_posix() == Path(path).as_posix()), None) or \
        next((e for e in entries if Path(e[key]).name == Path(path).name), None)


def check_storyboard(board: dict, inputs: dict, present: frozenset[str] = frozenset()) -> list[str]:
    """Everything wrong with a storyboard that its schema cannot say. A composition folder in `present` counts
    as there: its files came with the storyboard and are written once it passes."""
    def has_page(folder: str) -> bool:
        return folder in present or (Path(folder) / "index.html").exists()

    problems = []
    if "music" in board and not _match(board["music"]["path"], inputs["music"], "path"):
        problems.append(f"music {board['music']['path']!r} is not one of the creator's music files")
    if "look" in board:
        look = _match(board["look"]["path"], _looks(inputs), "path")
        if look is None:
            problems.append(f"look {board['look']['path']!r} is not one of the creator's LUTs or OpenShot's own")
        elif not Path(look["path"]).is_file():      # OpenShot would quietly leave the picture as it is
            problems.append(f"look {look['path']} is not there any more")
    if "overlay" in board and not has_page(board["overlay"]["path"]):
        problems.append(f"overlay {board['overlay']['path']} has no index.html")
    known = styles.load(inputs.get("project"))
    if board.get("type", styles.DEFAULT) not in known:
        problems.append(f"type {board['type']!r} is not a style; the styles are {', '.join(sorted(known))}")
    for n, label in enumerate(board.get("labels", []), start=1):
        first, last = label.get("scenes", [1, len(board["scenes"])])
        if not 1 <= first <= last <= len(board["scenes"]):
            problems.append(f"label {n}: scenes {first}-{last} are not in order inside the {len(board['scenes'])} scenes")
    starts = [section["from"] for section in board.get("sections", [])]
    if starts and starts[0] != 1:
        problems.append("sections: the first starts at scene 1")
    if any(b <= a for a, b in zip(starts, starts[1:])):
        problems.append("sections: each starts after the one before")
    for section in board.get("sections", []):
        if section["from"] > len(board["scenes"]):
            problems.append(f"sections: {section['title']} starts at scene {section['from']}, "
                            f"but there are {len(board['scenes'])}")
    for n, scene in enumerate(board["scenes"], start=1):
        visual, label = scene["visual"], f"scene {n} ({scene['visual']['type']})"
        if visual["type"] == "footage":
            f = _match(visual["source"], inputs["footage"], "name")
            if f is None:
                problems.append(f"{label}: {visual['source']!r} is not one of the recordings")
            elif not 0 <= visual["start"] < visual["end"] <= f["duration"] + 1e-3:
                problems.append(f"{label}: {visual['start']}-{visual['end']}s is not inside the "
                                f"{f['duration']:.2f}s recording")
        elif visual["type"] == "asset":
            a = _match(visual["path"], inputs["assets"], "path")
            if a is None:
                problems.append(f"{label}: {visual['path']!r} is not one of the creator's assets")
            elif a["kind"] == "clip" and visual.get("start", 0) >= a["duration"]:
                problems.append(f"{label}: starts after the end of the {a['duration']:.2f}s clip")
        elif visual["type"] == "composition" and not has_page(visual["path"]):
            problems.append(f"{label}: {visual['path']} has no index.html")
        for b in scene.get("broll", []):
            if not _match(b["path"], inputs["assets"], "path"):
                problems.append(f"{label}: B-roll {b['path']!r} is not one of the creator's assets")
        if "broll" in scene and visual["type"] != "footage":
            problems.append(f"{label}: B-roll goes over footage; make the asset a scene of its own instead")
        problems += [f"{label}: {problem}" for problem in _move_problems(scene, a if visual["type"] == "asset" else None)]
        if (visual["type"] in ("title", "composition") or (visual["type"] == "asset" and a and a["kind"] == "image")
                or (visual["type"] == "generated" and visual["kind"] == "picture")):
            if "duration" not in scene and "narration" not in scene:
                problems.append(f"{label}: give it a duration, or narration to set one")
    return problems


def _style(scene: dict) -> str:
    """The transition a scene opens with, or "cut"."""
    return scene.get("transition", {}).get("style", "cut")


def check_choices(board: dict, slug: str | None, signature: str = "") -> list[str]:
    """What a storyboard Frameflow asked for leaves unsaid about its cuts and camera, and where it styles too many
    cuts. A style named in `signature`, the direction's signature move, may repeat. For one check_storyboard passes;
    an older or hand-made storyboard may leave all of it out."""
    def draws_the_eye(style: str) -> bool:
        try:
            entry = transitions.find(style, slug)
        except TransitionError:     # said by _transitions, as is a style there is not
            return False
        return entry is not None and transitions.styled(entry)

    problems, styled = [], []
    for n, scene in enumerate(board["scenes"], start=1):
        if n == 1 and "transition" in scene:
            problems.append("scene 1: nothing comes before it, so it has no transition")
        elif n > 1 and "transition" not in scene:
            problems.append(f'scene {n}: say how it is cut to: "cut", or a transition')
        elif n > 1 and (style := _style(scene)) != "cut" and draws_the_eye(style):
            styled.append(style)
        if scene["visual"]["type"] in ("footage", "asset") and "moves" not in scene:
            problems.append(f"scene {n}: say how its camera moves; an empty list holds it still")
    styled = [s for s in styled if not re.search(rf"\b{re.escape(s.replace('-', ' '))}\b", signature, re.IGNORECASE)]
    cuts, kinds = len(board["scenes"]) - 1, list(dict.fromkeys(styled))
    if len(styled) > (most := max(1, cuts // 4)):
        problems.append(f'{len(styled)} styled transitions in {cuts} cuts; at most {most}, so make the others "cut" '
                        f"or a simple one")
    if len(kinds) > 2:
        problems.append(f"{len(kinds)} kinds of styled transition ({', '.join(kinds)}); at most 2 in a video")
    return problems


_NOT_MOVED = {"title": "a title", "composition": "a composition", "generated": "a generated picture or clip"}


def _span(move: dict) -> tuple[float, float] | None:
    """The seconds of source a zoom covers, when its times are numbers; None while words name them."""
    start, end = (move.get("at"), move.get("until")) if move["move"] == "punch" else (move.get("from", 0.0), move.get("to"))
    end = float("inf") if end is None else end
    return (start, end) if all(isinstance(x, (int, float)) for x in (start, end)) else None


def _move_problems(scene: dict, asset: dict | None) -> list[str]:
    """What is wrong with a scene's moves that the storyboard alone shows."""
    moves, kind = scene.get("moves", []), scene["visual"]["type"]
    if not moves:
        return []
    if kind in _NOT_MOVED:
        return [f"moves go on footage or a clip, not {_NOT_MOVED[kind]}"]
    problems = []
    if asset and asset["kind"] == "image" and any(m["move"] in ("punch", "ramp") for m in moves):
        problems.append("an image takes a push or a pull only")
    for move in moves:
        if move["move"] == "ramp" and kind == "footage":
            problems.append("a ramp would change the voice; ramp a clip nobody talks in")
        elif move["move"] == "ramp" and move["to"] <= move["from"]:
            problems.append("its ramp ends before it starts")
    zooms = [(m["move"], _span(m)) for m in moves if m["move"] != "ramp"]
    for i, (first, a) in enumerate(zooms):
        for second, b in zooms[i + 1:]:
            if a and b and max(a[0], b[0]) < min(a[1], b[1]):
                problems.append(f"its {first} and {second} overlap; one zoom at a time")
    return problems


def _talking(folder: Path, asset: dict) -> float:
    """Seconds of talking the eyes' study heard in a clip; 0 when it was not studied."""
    study = folder / asset.get("eyes", "") / eyes.STUDY
    return json.loads(study.read_text(encoding="utf-8")).get("speech_seconds", 0.0) if asset.get("eyes") and study.is_file() else 0.0


def _cached(folder: Path, kind: str, key: str, suffix: str) -> Path:
    return folder / kind / f"{hashlib.sha256(key.encode()).hexdigest()[:16]}{suffix}"


def _seconds(path: Path) -> float:
    return float(probe(path)["format"]["duration"])


@functools.cache
def _level(path: Path | str) -> float:
    """The volume that brings this recording or voice line to the platforms' level."""
    return level_db(*loudness(path))


def _said_at(words: list[dict], phrase: str) -> float | None:
    """When the first word of `phrase` is said, where all its words are said in a row."""
    want = tokenize(phrase)
    said = [(w["start"], t) for w in words for t in tokenize(w["text"])]
    for i in range(len(said) - len(want) + 1):
        if want and [t for _, t in said[i:i + len(want)]] == want:
            return said[i][0]
    return None


def _to_beat(beat_times: list[float], cursor: float, length: float, needed: float,
             longest: float = float("inf"), words: list[dict] = (), offset: float = 0.0) -> float:
    """The scene's length, changed so the cut after it lands on the nearest beat it can, at most a beat away.

    The scene keeps what its narration needs and at least half its length, and takes no more of its
    footage or clip than there is. Over footage that is heard, the cut does not move across a word
    (`words` are timed in the recording, `offset` seconds from the timeline).
    """
    if len(beat_times) < 2:
        return length
    cut, beat = cursor + length, 60 / beats.tempo(beat_times)
    for b in sorted(beat_times, key=lambda b: abs(b - cut)):
        low, high = sorted((cut, b))
        if high - low > beat:
            break
        if max(needed, length / 2) <= b - cursor <= longest + 1e-6 and \
                not any(w["start"] - offset < high and low < w["end"] - offset for w in words):
            return round(b - cursor, 6)
    return length


def _crop_keys(folder: Path, footage: dict, width: int, height: int) -> list[dict]:
    """Where a recording's crop goes to keep the face in frame, worked out once per recording and size."""
    path = folder / footage["folder"] / f"framing-{width}x{height}.json"
    if not path.exists():
        info = analyze(footage["source"])
        first_cut._write_json(path, reframe.crop_keys(
            reframe.face_centres(footage["source"]), (width, height), (info.width, info.height),
            reframe.picture_area(footage["source"])))
    return json.loads(path.read_text(encoding="utf-8"))


def _heard_end(scenes: list[dict], n: int, pauses: list[dict], fps: float) -> float:
    """Where scene n's footage ends when it is heard: at least as far into its pause as first-cut cuts, a quarter
    of a second after the words (a span ending 0.12 s after "work" clipped it), unless the next scene plays on sooner."""
    visual = scenes[n]["visual"]
    end = visual["end"]
    pause = next((p for p in pauses if p["start"] <= end <= p["end"]), None)
    if pause is not None:
        end = max(end, place_in_pause(pause, "keep", "remove", fps))
        after = scenes[n + 1]["visual"] if n + 1 < len(scenes) else {}
        if after.get("source") == visual["source"] and visual["end"] <= after["start"] < end:
            end = after["start"]        # the next scene starts in this pause: play straight on into it
    return frame_align(end, fps)


def _transitions(board: dict, spans: list[dict], ir: dict, inputs: dict,
                 heard_across: set[int]) -> tuple[list[dict], list[str]]:
    """The storyboard's transitions as IR clips, each over the cut into its scene, and what is wrong with the rest,
    which stay plain cuts. `heard_across` holds the scenes whose opening cut falls inside a word heard on camera."""
    fps, allowed, made, problems = ir["project"]["fps"], board.get("transitions", "all"), [], []
    cutaways = [c for t in ir["tracks"] if t["type"] == "broll" for c in t["clips"]]
    for n, scene in enumerate(board["scenes"][1:], start=2):
        style = _style(scene)
        if style == "cut" or allowed == "none":
            continue
        try:
            entry = transitions.find(style, inputs.get("project"))
        except TransitionError as e:        # a creator's file takes a library name, so none can be told apart
            return [], [str(e)]
        if entry is None:
            problems.append(f"scene {n}: {style!r} is not a transition")
            continue
        if allowed == "simple" and transitions.styled(entry):
            continue
        beside = spans[n - 2:n]
        shorter = min(s["end"] - s["start"] for s in beside) * fps
        half = min(round(scene["transition"].get("seconds", entry["seconds"]) * fps / 2), int(shorter / 6 + 1e-6))
        if half < 2:        # under four frames it would only flicker
            continue
        cut = round(spans[n - 1]["start"] * fps)
        start, end = (cut - half) / fps, (cut + half) / fps
        why = None
        if any(c["timeline_start"] < end and start < c["timeline_start"] + c["timeline_duration"] for c in cutaways):
            why = "B-roll plays across its cut"
        elif n in heard_across:
            why = "a word is said across its cut"
        elif "overlay" in board and any(s["visual"]["type"] in ("title", "composition") for s in board["scenes"][n - 2:n]):
            why = "a title or composition beside its cut is over the overlay"
        if why:
            problems.append(f"scene {n}: {why}, so it cannot open with {style}")
            continue
        made.append({"id": f"clip{len(made) + 1}", "timeline_start": round(start, 6),
                     "timeline_duration": round(2 * half / fps, 6), "generator": "transition",
                     "generator_params": {"style": style}})
    return made, problems


def build_ir(folder: Path, board: dict, brief: dict, inputs: dict, spans: list | None = None,
             dry: bool = False) -> dict:
    """The storyboard as an IR, making the voiceover and still clips it needs. A `spans` list is filled
    with each scene's place on the timeline. A `dry` run is for its refusals (see check_buildable): it makes
    the voiceover, which sets the lengths, and no picture."""
    width, height = SIZES[brief["aspect"]]
    fps = brief.get("fps") or (round(analyze(inputs["footage"][0]["source"]).nominal_fps)
                               if inputs["footage"] else 30)
    voice_name = board.get("voice") or next(iter(voiceover.voices()), None)   # the first listed: Piper's when installed
    main, titles, graphics, fixed_captions, voice, said, cutaways = [], [], [], [], [], [], []
    cursor, problems, cuts = 0.0, [], []
    cut_to_beat = board.get("music", {}).get("cut_to_beat")
    beat_times = [round(frame_align(b, fps), 6) for b in
                  beats.beats(_match(board["music"]["path"], inputs["music"], "path")["path"])] if cut_to_beat else []
    look = board.get("look")
    # The look grades the main track's picture, and B-roll takes it from there (broll.place); graphics keep their colours.
    lut = look and {"path": _match(look["path"], _looks(inputs), "path")["path"],
                    **({"intensity": look["intensity"]} if "intensity" in look else {})}
    overlay = board.get("overlay")
    style = board.get("type", styles.DEFAULT)     # the type style of every title, caption and card
    if board.get("caption_style", {}).get("place") == "bottom_right" and brief["aspect"] == "9:16":
        problems.append("caption_style: bottom_right is where the platform's buttons sit in a 9:16 video; "
                        "put the captions in another place")
    for n, label in enumerate(board.get("labels", []), start=1):
        if label.get("place") == "bottom_right" and brief["aspect"] == "9:16":
            problems.append(f"label {n}: bottom_right is where the platform's buttons sit in a 9:16 video; "
                            f"put it in another place")
    spans = [] if spans is None else spans       # each scene's place on the timeline
    everything_said = []                         # every word heard, for the overlay
    heard_across = set()                         # the scenes whose opening cut falls inside a word that is heard

    for n, scene in enumerate(board["scenes"], start=1):
        visual = scene["visual"]
        spoken = None
        if "narration" in scene:
            wav = _cached(folder, "voice", f"{voice_name}|{scene['narration']}", ".wav")
            if not wav.exists() or not wav.with_suffix(".json").exists():
                voiceover.speak(scene["narration"], wav, voice_name)
            spoken = (wav, _seconds(wav))
        needed = spoken[1] + VOICE_LEAD_SECONDS + VOICE_TAIL_SECONDS if spoken else 0.0
        moves, ramp, window = scene.get("moves", []), None, None     # window: the source seconds the zooms span

        if visual["type"] == "footage":
            f = _match(visual["source"], inputs["footage"], "name")
            start, end = frame_align(visual["start"], fps), frame_align(visual["end"], fps)
            recording_words = json.loads((folder / f["folder"] / first_cut.TIMING_FILE).read_text(encoding="utf-8"))["words"] \
                if scene.get("moves") else []
            for move in scene.get("moves", []):
                for key in ("at", "until", "from", "to"):
                    if isinstance(move.get(key), str) and _said_at(
                            [w for w in recording_words if start <= w["start"] < end], move[key]) is None:
                        problems.append(f"scene {n}: its {move['move']} is at {move[key]!r}, which is not said in it")
            said_here = [w for w in recording_words if start <= w["start"] < end]
            moves = [{k: _said_at(said_here, v) if isinstance(v, str) and k != "move" else v for k, v in m.items()}
                     for m in moves]
            moves = [m for m in moves if None not in m.values()]
            window = (start, end)
            pieces = [(start, end)]     # what of the recording plays, a clip each
            if not spoken:      # under narration the recording is turned right down, so no word of it is clipped
                timing = json.loads((folder / f["folder"] / first_cut.TIMING_FILE).read_text(encoding="utf-8"))
                # A long pause at an edge is cut as one inside is, whatever the next scene plays.
                start, end = trim_edges(start, _heard_end(board["scenes"], n - 1, timing.get("pauses", []), fps),
                                        timing.get("pauses", []), fps)
                pieces = kept_pieces(start, end, timing.get("pauses", []), fps)     # a long scene keeps its pace
            length = sum(b - a for a, b in pieces)
            if length + 1e-6 < needed:
                problems.append(f"scene {n}: the narration needs {needed:.1f}s but the footage span "
                                f"is {length:.1f}s; lengthen the span or shorten the narration")
            if beat_times:      # under narration the recording is not heard, so its words do not hold the cut
                # Only the last piece's out point moves, and it keeps at least a frame.
                last_in, earlier = pieces[-1][0], sum(b - a for a, b in pieces[:-1])
                length = _to_beat(beat_times, cursor, length, max(needed, earlier + 1 / fps),
                                  earlier + f["duration"] - last_in, [] if spoken else timing["words"],
                                  last_in - (cursor + earlier))
                pieces[-1] = (last_in, round(last_in + length - earlier, 6))
            clips = [{"source": f["source"], "source_in": a, "source_out": b} for a, b in pieces]
            if not spoken:
                heard_across |= {scene for scene, at in ((n, pieces[0][0]), (n + 1, pieces[-1][1]))
                                 if any(w["start"] + 1 / fps < at < w["end"] - 1 / fps for w in timing["words"])}
        else:
            length = _to_beat(beat_times, cursor, frame_align(max(scene.get("duration", 0.0), needed), fps), needed)
            clip = None
            if visual["type"] == "asset":
                a = _match(visual["path"], inputs["assets"], "path")
                if a["kind"] == "image":
                    held = "moves" in scene     # none, or its push made as keyframes instead
                    mp4 = _cached(folder, "stills", f"{a['path']}|{width}x{height}|{fps}|{length}"
                                  + ("|still" if held else ""), ".mp4")
                    if not mp4.exists() and not dry:
                        still_to_clip(a["path"], mp4, width, height, fps, length, **({"zoom": False} if held else {}))
                    clip = {"source": mp4.resolve().as_posix(), "source_in": 0.0, "source_out": length}
                    window = (0.0, length)
                else:
                    start = frame_align(visual.get("start", 0.0), fps)
                    # As long as asked, and never shorter than its narration; with neither, the rest of the clip.
                    length = frame_align(max(scene.get("duration", 0.0), needed) or a["duration"] - start, fps)
                    ramp = next((m for m in scene.get("moves", []) if m["move"] == "ramp"), None)
                    if ramp and (talk := _talking(folder, a)) >= MIN_AUDIBLE_SECONDS:
                        problems.append(f"scene {n}: a ramp would change the voice; {Path(a['path']).name} "
                                        f"has {talk:.1f}s of talking")
                    if ramp and (used := motion.source_after(motion.speed_keys(ramp), start, length)) > a["duration"] + 1e-3:
                        problems.append(f"scene {n}: the ramp needs {used - start:.1f}s of the clip from "
                                        f"{start:.1f}s, and it has {a['duration'] - start:.1f}s")
                    elif not ramp and start + length > a["duration"] + 1e-3:
                        problems.append(f"scene {n}: the clip has {a['duration'] - start:.1f}s from "
                                        f"{start:.1f}s, but the scene needs {length:.1f}s")
                    if not ramp:
                        length = _to_beat(beat_times, cursor, length, needed, a["duration"] - start)
                        clip = {"source": a["path"], "source_in": start, "source_out": start + length}
                    else:
                        keys = motion.speed_keys(ramp)
                        ramp_end = ramp["to"] + motion.EASE_SECONDS
                        # The beat takes its length from the normal-speed part after the ramp; a ramp that
                        # runs to the scene's end leaves the cut where it is.
                        if motion.source_after(keys, start, length) > ramp_end:
                            length = _to_beat(beat_times, cursor, length,
                                              max(needed, motion.timeline_seconds(keys, start, ramp_end)),
                                              motion.timeline_seconds(keys, start, a["duration"]))
                        clip = {"source": a["path"], "source_in": start, "speed": keys,
                                "source_out": round(motion.source_after(keys, start, length), 6)}
                    window = (start, clip["source_out"])
            elif visual["type"] != "generated":     # only a dry run meets one, not made yet: a length and no clip
                if visual["type"] == "title":
                    made = {"generator": "type", "style": style, "text": visual["text"],
                            "generator_params": {"layout": "title"}}
                else:
                    made = {"generator": "hyperframes",
                            "generator_params": {"composition": str(Path(visual["path"]).resolve())}}
                titles.append({"timeline_start": cursor, "timeline_duration": length, **made})
            clips = [clip] if clip else []
        clip_start = cursor
        zoom = window and motion.scale_keys(moves, *window, fps)
        for clip in clips:      # back to back
            clip.update(timeline_start=clip_start, timeline_duration=round(
                motion.timeline_seconds(clip.get("speed"), clip["source_in"], clip["source_out"]), 6))
            clip_start = round(clip_start + clip["timeline_duration"], 6)
            if spoken or "speed" in clip:       # a ramp would play the clip's own sound warped
                clip["volume_db"] = UNDER_NARRATION_DB
            elif visual["type"] == "footage" and (gain := _level(f["source"])):
                clip["volume_db"] = gain
            if brief["aspect"] != "16:9":       # a reel or a square post: footage fills the frame
                clip["transform"] = {"fill": True}
                if visual["type"] == "footage":     # ...with the speaker kept in it
                    x = reframe.clip_offset(_crop_keys(folder, f, width, height), clip["source_in"], clip["source_out"])
                    if x:
                        clip["transform"]["position"] = {"x": x}
            if visual["type"] == "footage" and overlay and "footage_y" in overlay:     # clear of the overlay's panel
                clip.setdefault("transform", {}).setdefault("position", {})["y"] = overlay["footage_y"]
            if zoom:
                clip.setdefault("transform", {})["scale"] = zoom
            if lut:
                clip["effects"] = [{"type": "lut", "params": dict(lut)}]
            main.append(clip)
        heard = []      # what the scene says on the timeline, a run per clip: the narration, else the footage's speech
        if board.get("spoken_captions") or "cards" in scene or "broll" in scene or overlay:
            if spoken:
                words = json.loads(spoken[0].with_suffix(".json").read_text(encoding="utf-8"))
                heard = [captions.run(words, 0.0, length - VOICE_LEAD_SECONDS, cursor + VOICE_LEAD_SECONDS)]
            elif visual["type"] == "footage":
                heard = [captions.run(timing["words"], c["source_in"], c["source_out"], c["timeline_start"])
                         for c in clips]
        heard_words = [w for run in heard for w in run["words"]]
        everything_said += heard_words
        if "caption" in scene:
            fixed_captions.append({"timeline_start": cursor, "timeline_duration": length,
                                   "generator": "type", "style": style, "text": scene["caption"],
                                   **({"generator_params": board["caption_style"]} if board.get("caption_style") else {})})
        elif board.get("spoken_captions"):
            said += heard       # a run at a time, so no line crosses a cut
        for card in scene.get("cards", []):
            at = cursor
            if "when" in card:
                at = _said_at(heard_words, card["when"])
                if at is None:
                    problems.append(f"{card['when']!r} is not said in scene {n}, so the {card['text']!r} card "
                                    f"has no moment to come up; use words from its narration or transcript")
                    continue
            at = round(frame_align(at, fps), 6)
            until = round(frame_align(min(at + card.get("duration", CARD_SECONDS), cursor + length), fps), 6)
            if any(g["timeline_start"] < until and at < g["timeline_start"] + g["timeline_duration"]
                   for g in titles + graphics):
                problems.append(f"scene {n}: the {card['text']!r} card would be on screen with another graphic; "
                                f"put cards over footage or an asset, one at a time")
                continue
            graphics.append({"timeline_start": at, "timeline_duration": round(until - at, 6),
                             "generator": "type", "style": style, "text": card["text"],
                             "generator_params": {"layout": card["kind"],
                                                  **{k: card[k] for k in ("subtitle", "price") if k in card}}})
        for b in scene.get("broll", []):
            at = cursor
            if "when" in b:
                at = _said_at(heard_words, b["when"])
                if at is None:
                    problems.append(f"{b['when']!r} is not said in scene {n}, so the B-roll {b['path']!r} "
                                    f"has no moment to cut away at; use words from its transcript or narration")
                    continue
            cutaways.append({"label": f"scene {n}: B-roll {b['path']!r}", "at": at, "start": b.get("start", 0.0),
                             "path": _match(b["path"], inputs["assets"], "path")["path"],
                             "duration": min(b.get("duration", BROLL_SECONDS), cursor + length - at)})
        if spoken:
            voice.append({"source": spoken[0].resolve().as_posix(), "source_in": 0.0,
                          "source_out": spoken[1], "timeline_start": round(cursor + VOICE_LEAD_SECONDS, 6),
                          "timeline_duration": spoken[1],
                          **({"volume_db": gain} if (gain := _level(spoken[0])) else {})})
        spans.append({"start": cursor, "end": round(cursor + length, 6)})
        cursor = round(cursor + length, 6)
        cuts.append(cursor)

    moments = {}
    for name, phrase in (overlay or {}).get("moments", {}).items():
        at = _said_at(everything_said, phrase)
        if at is None:
            problems.append(f"{phrase!r} is not said in the video, so the overlay's moment {name!r} has no time; "
                            f"use words from its narration or transcript")
        else:
            moments[name] = round(at, 6)
    if problems:
        raise ProduceError("the storyboard needs fixing:\n" + "\n".join(f"  {p}" for p in problems))
    overlaid = []
    if overlay and not dry:     # told the video's length, where each scene falls and when each moment is said
        data = {"scenes": spans, "moments": moments, **({"split": overlay["split"]} if "split" in overlay else {})}
        page = hyperframes.overlay(Path(overlay["path"]).resolve(), folder, cursor, data)
        overlaid.append({"timeline_start": 0.0, "timeline_duration": cursor, "generator": "hyperframes",
                         "generator_params": {"composition": str(page.resolve())}})

    if cut_to_beat and len(cuts) > 1 and not dry:
        off = [str(n) for n, c in enumerate(cuts[:-1], start=1) if not any(abs(c - b) < 1e-3 for b in beat_times)]
        print(f"    {len(cuts) - 1 - len(off)} of {len(cuts) - 1} cuts on the beat"
              + (f", at {beats.tempo(beat_times):.0f} BPM" if len(beat_times) > 1 else ": the music has no steady beat")
              + (f"; the cut after scene {', '.join(off)} stays put: a word, the narration or the end of a clip "
                 f"is in the way, or the music has stopped" if off and len(beat_times) > 1 else ""))
    held = []       # a label is a type clip from the start of its first scene to the end of its last
    for label in board.get("labels", []):
        first, last = label.get("scenes", [1, len(spans)])
        held.append([{"timeline_start": spans[first - 1]["start"],
                      "timeline_duration": round(spans[last - 1]["end"] - spans[first - 1]["start"], 6),
                      "generator": "type", "style": style, "text": label["text"],
                      "generator_params": {"layout": "lower", **{k: label[k] for k in ("place", "size") if k in label}}}])
    if overlay:     # a title is drawn over the overlay, as a card is
        titles, graphics = [], sorted(titles + graphics, key=lambda g: g["timeline_start"])
    tracks = [("V1", "video", main), ("Titles", "graphics", titles), ("Overlay", "graphics", overlaid),
              ("Graphics", "graphics", graphics),
              *((f"Label {n}", "graphics", clips) for n, clips in enumerate(held, start=1)),
              ("Captions", "captions", fixed_captions), ("Voice", "audio", voice)]
    if "music" in board:
        m = _match(board["music"]["path"], inputs["music"], "path")
        level = board["music"].get("volume_db", -18.0 if voice else -6.0)
        length = min(cursor, m["duration"])
        tracks.append(("Music", "audio", [{"source": m["path"], "source_in": 0.0, "source_out": length,
                                           "timeline_start": 0.0, "timeline_duration": length,
                                           "volume_db": level,
                                           "fade_out": {"sound": min(2.0, length / 4)}}]))
    ir = {"schema_version": IR_SCHEMA_VERSION,
          "project": {"name": brief["title"], "width": width, "height": height, "fps": fps,
                      "source_frame_rate_mode": "cfr"},
          # Audio tracks go above the picture: the bottom track is the main one.
          "tracks": [{"id": tid, "type": kind,
                      "clips": [{"id": f"clip{i}", **c} for i, c in enumerate(clips, start=1)]}
                     for tid, kind, clips in tracks if clips or tid == "V1" or (tid == "Captions" and said)]}
    if cutaways:
        problems = broll.place(ir, cutaways, 0)
        if problems:
            raise ProduceError("the storyboard needs fixing:\n" + "\n".join(f"  {p}" for p in problems))
        if not dry:
            broll.make_stills(ir, folder)
    crossed, problems = _transitions(board, spans, ir, inputs, heard_across)
    if problems and dry:
        raise ProduceError("the storyboard needs fixing:\n" + "\n".join(f"  {p}" for p in problems))
    for problem in problems:
        print(f"    ! {problem}; a plain cut instead")
    if crossed:     # over the scenes, and under everything laid on them
        above = next((i for i, t in enumerate(ir["tracks"]) if t["id"] not in ("V1", broll.TRACK_ID, "Titles")),
                     len(ir["tracks"]))
        ir["tracks"].insert(above, {"id": "Transitions", "type": "transitions", "clips": crossed})
    if said and not dry:
        first_cut._step("Drawing word-by-word captions")
        print(f"    {captions.add(ir, said, folder, (overlay or {}).get('split'), style=style)} lines")
    return ir


def check_buildable(folder: Path, board: dict, brief: dict, inputs: dict) -> list[str]:
    """What a build would refuse in a storyboard that passes check_storyboard, found without rendering: no
    picture, graphic or project is made. The voiceover is, since it sets the lengths, and the build reuses it."""
    try:
        build_ir(folder, board, brief, inputs, dry=True)
    except ProduceError as e:
        # Less "the storyboard needs fixing:"; a refusal of one line is the problem itself.
        return [line.strip() for line in str(e).splitlines()[1:]] or [str(e)]
    return []


def _picture_problem(text: str) -> dict:
    """A picture problem as look.check words it ("0:07.00: black"), with its second on the timeline."""
    clock = re.match(r"(\d+):(\d+(?:\.\d+)?): (.*)", text, re.S)
    if not clock:
        return {"at": None, "what": text}
    return {"at": int(clock[1]) * 60 + float(clock[2]), "what": clock[3]}


def source_digest(folder: Path) -> str:
    """What a build is built from, as one value: the storyboard and the brief as they are on disk. A
    report carries it, so a reader can tell a report of this storyboard from one of an older one."""
    digest = hashlib.sha256()
    for name in (STORYBOARD_FILE, BRIEF_FILE):
        path = folder / name
        digest.update(path.read_bytes() if path.is_file() else b"")
        digest.update(b"\0")
    return digest.hexdigest()


def project_path(folder: Path, brief: dict) -> Path:
    stem = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in brief["title"]).strip("-") or "video"
    return folder / f"{stem}{EDITORS[DEFAULT].suffix}"


def preview_path(folder: Path, brief: dict) -> Path:
    project = project_path(folder, brief)
    return project.with_name(f"{project.stem}-preview.mp4")


def build(folder: Path, open_it: bool = False, budget: float = 0.0) -> Path:
    """Build the confirmed storyboard into the editor's project, in the video's project's brand kit when it has one."""
    with hyperframes.kit_file(_project_kit(_read(folder, INPUTS_FILE))):
        return _build(folder, open_it, budget)


def _make_transitions(ir: dict, folder: Path, inputs: dict, spans: list[dict]) -> list[dict]:
    """Draw the IR's transitions, in place, and say what went otherwise than asked. A row for each: its scene,
    the second of its cut, how long it is, its style, and why it is not drawn in that style, or None."""
    placed = [c["timeline_duration"] for t in ir["tracks"] if t["type"] == "transitions" for c in t["clips"]]
    if not placed:
        return []
    first_cut._step("Making the transitions")
    shots = {}
    for path, entry in [(f["source"], f) for f in inputs["footage"]] + [(a["path"], a) for a in inputs["assets"]]:
        study = folder / entry.get("eyes", "") / eyes.STUDY
        if "eyes" in entry and study.is_file():
            shots[path] = json.loads(study.read_text(encoding="utf-8")).get("cuts", [])
    rows = [{"scene": min(range(len(spans)), key=lambda i: abs(spans[i]["start"] - row["at"])) + 1, "at": row["at"],
             "seconds": seconds, "style": row["style"], "why": row["why"]}
            for row, seconds in zip(transition_clips.render_generated(ir, folder, inputs.get("project"), shots), placed)]
    for why in dict.fromkeys(row["why"] for row in rows if row["why"]):
        names = ", ".join(sorted({row["style"] for row in rows if row["why"] == why}))
        print(f"    ! {names}: {why if _plain(why) else f'drawn simply instead: {why}'}")
    return rows


def _plain(why: str | None) -> bool:
    """Whether a transition's `why` says it could not be made at all."""
    return (why or "").startswith("left as a plain cut")


def _build(folder: Path, open_it: bool, budget: float) -> Path:
    built_from = source_digest(folder)      # before anything is read: a change during the build is a change after it
    inputs = _read(folder, INPUTS_FILE)
    brief = _read(folder, BRIEF_FILE, "brief")
    board = _read(folder, STORYBOARD_FILE, "storyboard")
    problems = check_storyboard(board, inputs)
    if problems:
        raise ProduceError(f"{folder / STORYBOARD_FILE} needs fixing:\n" + "\n".join(f"  {p}" for p in problems))
    if any("transition" in scene for scene in board["scenes"]):       # one that answers none was never asked
        for problem in check_choices(board, inputs.get("project"), direction.signature(folder)):
            print(f"    ! {problem}")
    if any(scene["visual"]["type"] == "generated" for scene in board["scenes"]):
        first_cut._step(f"Making the generated pictures and clips (this video's cap: ${budget:.2f})")
        board, inputs, spent = generate.make_all(folder, board, inputs, brief["aspect"], budget)
        print(f"    spent about ${spent:.2f}")


    first_cut._step("Recording the voiceover and preparing the pictures")
    spans, joins = [], None
    ir = build_ir(folder, board, brief, inputs, spans)
    if any(c.get("generator") == "type" and "source" not in c for t in ir["tracks"] for c in t["clips"]):
        first_cut._step("Drawing titles, cards and captions")
        clips.render_generated(ir, folder)
    if any(c.get("generator") == "hyperframes" and "source" not in c for t in ir["tracks"] for c in t["clips"]):
        first_cut._step("Rendering compositions with HyperFrames")
        hyperframes.render_generated(ir, folder)
    crossed = _make_transitions(ir, folder, inputs, spans)

    first_cut._step("Building the project")
    editor = EDITORS[DEFAULT]
    ir_path = folder / IR_FILE
    (folder / REPORT_FILE).unlink(missing_ok=True)      # the last report is of the project about to be replaced
    preview_path(folder, brief).unlink(missing_ok=True)     # and so is the last preview
    (folder / LOOK_DIR / "look.json").unlink(missing_ok=True)   # and the agent's look at it
    first_cut._write_json(ir_path, ir)
    project = editor.compile_file(ir_path, project_path(folder, brief))
    total = max((c["timeline_start"] + c["timeline_duration"] for t in ir["tracks"] for c in t["clips"]), default=0)
    print(f"    {len(board['scenes'])} scenes, {total:.1f}s (brief asked for about {brief['target_seconds']}s)")
    for tid in ("V1", "Titles", "Transitions", "Overlay", "Graphics", "Captions", "Voice", "Music"):
        track = next((t for t in ir["tracks"] if t["id"] == tid), None)
        if track and track["clips"]:
            print(f"    {tid}: {len(track['clips'])} clip(s)")
    if "look" in board:
        print(f"    look: {Path(board['look']['path']).name}, a Color Map effect on each picture clip")
    words = {f["source"]: json.loads(
        (folder / f["folder"] / first_cut.TIMING_FILE).read_text(encoding="utf-8"))["words"] for f in inputs["footage"]}

    def said(clip: dict) -> list[dict]:
        """What a main-track clip says aloud: its recording's words, none under narration, where the recording is
        turned right down, and none from an asset or a still."""
        return [] if clip.get("volume_db", 0.0) <= UNDER_NARRATION_DB else words.get(clip["source"], [])

    if any(said(c) for c in ir["tracks"][0]["clips"]):
        first_cut._step("Listening to every cut")
        try:
            checks = verify_joins(ir, said)
        except VerificationError as e:
            print(f"    skipped: {e}")
            joins = {"skipped": str(e)}
        else:
            suspect = [c for c in checks if not c.ok]
            print(f"    {len(checks) - len(suspect)} of {len(checks)} joins sound clean")
            for check in suspect:
                print(f"    ! {check.summary}")
            joins = {"checked": len(checks), "suspect": [
                {"at": c.timeline_seconds, "before": c.expected_before, "after": c.expected_after, "heard": c.heard}
                for c in suspect]}
    picture = look.report(ir)
    if "problems" in picture:
        picture["problems"] = [_picture_problem(p) for p in picture["problems"]]
    report = {"of": built_from, "seconds": total, "target_seconds": brief["target_seconds"], "scenes": spans,
              "joins": joins, "picture": picture, "transitions": crossed}
    first_cut._write_json(folder / REPORT_FILE, report)     # built for the creator: the checks come before the preview
    styled = [transitions.styled(transitions.find(row["style"], inputs.get("project")))
              for row in crossed if not _plain(row["why"])]
    run_record.event("checks", seconds=report["seconds"], target_seconds=report["target_seconds"],
                     picture=report["picture"], joins=report["joins"],
                     transitions={"styled": sum(styled), "simple": len(styled) - sum(styled),
                                  "moves": sum(1 for scene in board["scenes"] if scene.get("moves")),
                                  "fallbacks": sum(1 for row in crossed if row["why"])})
    first_cut._step("Making a preview to watch in the app")
    try:
        report["preview"] = preview.render(ir, preview_path(folder, brief),
                                           *preview.size(ir["project"]["width"], ir["project"]["height"])).name
    except preview.PreviewError as e:
        print(f"    skipped: {e}")
        report["preview"] = {"skipped": str(e)}
    first_cut._write_json(folder / REPORT_FILE, report)
    if open_it:
        editor.open(project)
    return project


# --- look at the result ----------------------------------------------------------------

def look_times(duration: float, scene_starts: list[float]) -> list[float]:
    """When to take a frame of the built video: steadily through it, the first two seconds closely (the hook),
    and every scene's first frame. A frame within a quarter second of one already taken would show the same."""
    step = max(0.5, duration / 40)
    kept = [round(s + 0.05, 3) for s in scene_starts if s + 0.05 < duration]
    for t in [t for t in (0.0, 0.5, 1.0, 1.5, 2.0) if t < duration] + [i * step for i in range(math.ceil(duration / step - 1e-9))]:
        if all(abs(t - k) >= 0.25 for k in kept):
            kept.append(round(t, 3))
    return sorted(kept)


def _scene_at(scenes: list[dict], t: float) -> int:
    return next((n for n, s in enumerate(scenes, start=1) if s["start"] <= t < s["end"]), len(scenes))


def _scene_line(scene: dict, opens: dict | None = None) -> str:
    """What a scene shows and says; `opens` is the build report's row for the transition into it."""
    visual = scene["visual"]
    shown = {"footage": lambda v: f"recording {Path(v['source']).name} {v['start']:.1f}-{v['end']:.1f} s",
             "asset": lambda v: f"{Path(v['path']).name}" + (f" from {v['start']:.1f} s" if "start" in v else ""),
             "title": lambda v: f"title \"{v['text']}\"",
             "composition": lambda v: f"composition {Path(v['path']).name}",
             "generated": lambda v: f"a generated {v['kind']}: {v['prompt']}"}[visual["type"]](visual)
    extra = [f"caption \"{scene['caption']}\"" if scene.get("caption") else "",
             f"narration \"{scene['narration']}\"" if scene.get("narration") else "",
             f"opens with {opens['style']}, {opens['seconds']:.1f} s" if opens else ""]
    return "; ".join([shown, *[e for e in extra if e]])


def render_video(folder: Path) -> Path:
    """--render: the built project, as the creator left it in OpenShot, as a full-size MP4 beside it, replacing
    the last one."""
    project = project_path(folder, _read(folder, BRIEF_FILE, "brief"))
    if not project.is_file():
        raise ProduceError("build the video first: --render renders its project")
    return render.project_video(project, project.with_suffix(".mp4"))


def check_look(doc: dict, seconds: float, scenes: int) -> list[str]:
    """What is wrong with a look's findings: a time outside the video, or a scene it doesn't have."""
    return ([f"finding {n}: at {f['at']} s is outside the video, which is {seconds:.2f} s long"
             for n, f in enumerate(doc["findings"], start=1) if f["at"] > seconds + 0.05]
            + [f"finding {n}: there is no scene {f['scene']}; the video has {scenes}"
               for n, f in enumerate(doc["findings"], start=1) if f.get("scene", 1) > scenes])


def look_at(folder: Path) -> tuple[str, Path | None]:
    """The look step. Without the agent's look.json: a sheet of the built preview and the request to judge it.
    With it: the agent's verdict and findings, checked."""
    if not (folder / REPORT_FILE).is_file():
        raise ProduceError("build the video first: --look-at looks at its preview")
    report = json.loads((folder / REPORT_FILE).read_text(encoding="utf-8"))
    preview_file = folder / report["preview"] if isinstance(report.get("preview"), str) else None
    if preview_file is None or not preview_file.is_file():
        raise ProduceError("build the video first: --look-at looks at its preview, and the last build made none")
    scenes, seconds = report["scenes"], report["seconds"]
    answer = folder / LOOK_DIR / "look.json"
    if answer.is_file():
        doc = _read(folder, f"{LOOK_DIR}/look.json", "look")
        problems = check_look(doc, seconds, len(scenes))
        if problems:
            raise ProduceError(f"{answer} needs fixing:\n" + "\n".join(f"  {p}" for p in problems))
        return ("\n".join([f"Verdict: {doc['verdict']}"] + [
            f"  {f['at']:.1f}s" + (f" (scene {f['scene']})" if "scene" in f else "") + f": {f['what']}. Fix: {f['fix']}"
            for f in doc["findings"]]), None)
    # A frame inside a transition is a blur of two scenes, so a scene is shown once its own has ended.
    opens = {row["scene"]: row for row in report.get("transitions", []) if not _plain(row["why"])}
    times = [t for t in look_times(seconds, [s["start"] + opens.get(n, {"seconds": 0.0})["seconds"] / 2
                                             for n, s in enumerate(scenes, start=1)])
             if not any(abs(t - row["at"]) < row["seconds"] / 2 for row in opens.values())]
    sheet = eyes.draw_sheet(eyes.frames_at(preview_file, times),
                            [f"{t:.1f}s, scene {_scene_at(scenes, t)}" for t in times], folder / LOOK_DIR / "sheet.jpg")
    board = _read(folder, STORYBOARD_FILE, "storyboard")
    lines = [f"- scene {n}, {s['start']:.2f}-{s['end']:.2f} s: {_scene_line(scene, opens.get(n))}"
             for n, (s, scene) in enumerate(zip(scenes, board["scenes"]), start=1)]
    direction = folder / "direction.json"
    contract = (f"\n## The direction\n\n```json\n{direction.read_text(encoding='utf-8').strip()}\n```\n"
                if direction.is_file() else "")
    picture = report.get("picture") or {}
    found = [f"- {p['at']:.1f} s: {p['what']}" if p.get("at") is not None else f"- {p['what']}"
             for p in picture.get("problems", [])]       # as _picture_problem keeps them
    joins = [f"- a join at {j['at']:.1f} s may clip a word" for j in (report.get("joins") or {}).get("suspect", [])]
    path = folder / LOOK_DIR / "request.md"
    path.write_text(f"""# Look at the video

The video is built. Look at it the way a viewer would, on the sheet of its frames, and say whether it does what the
plan and the storyboard say. Each frame on the sheet has its time and its scene.

Open the sheet: `{sheet.as_posix()}`

## The brief

```json
{json.dumps(_read(folder, BRIEF_FILE, "brief"), indent=2, ensure_ascii=False)}
```

## The scenes, as built

{chr(10).join(lines)}
{contract}
## What Frameflow's own checks found

{chr(10).join(found + joins) or "- nothing"}

## Judge

1. Each scene shows what the storyboard says it shows.
2. The first two seconds deliver the hook.
3. Text is readable, inside the frame and the platform's safe area, and off faces. In a vertical frame keep it clear
   of the top 14% and the bottom 35%, and of 6% at each side (Meta's guide for Reels; Shorts and TikTok keep more
   clear on the right).
4. Nothing is on screen that should not be: a stray picture, black, a wrong crop.
5. The rhythm of the cuts suits the video.
6. When there is a direction above, the video keeps to it.

Write `{(folder / LOOK_DIR / "look.json").as_posix()}` matching the schema below: `verdict` is `good` or `fix`, and each
finding says when (`at`, seconds; `scene` if it belongs to one), what is wrong and how to fix it, in words. Then run:

```
python -m project.produce "{folder.as_posix()}" --look-at
```

## Schema

```json
{_schema("look")}
```
""", encoding="utf-8")
    return f"Next: read {path}", path


def _job_name(args: argparse.Namespace) -> str:
    """The stage as the run record names it. A concept, a pick and a re-roll carry their value; a prompt and a
    pin's words are left out, since they can be long and the folder keeps them."""
    for stage in ("prepare", "shots", "brief", "storyboard", "reference", "concepts", "concept", "look_at",
                  "render", "direction", "choose", "reroll", "pin"):
        value = getattr(args, stage)
        if value is not None and value is not False:
            flag = "--" + stage.replace("_", "-")
            return f"produce {flag} {value}" if stage in ("concept", "choose", "reroll") else f"produce {flag}"
    return "produce --build"


def main() -> None:
    parser = argparse.ArgumentParser(description="Make a video from a prompt, as an editable project.")
    parser.add_argument("folder", help="where this video's files go, e.g. output/jacket-reel")
    stage = parser.add_mutually_exclusive_group(required=True)
    stage.add_argument("--prepare", metavar="PROMPT", help="start: the creator's prompt, in their words")
    stage.add_argument("--shots", action="store_true",
                       help="after prepare: check the agent's moments of each clip (eyes/moments.json)")
    stage.add_argument("--brief", action="store_true", help="check brief.json, every fact against its source")
    stage.add_argument("--storyboard", action="store_true", help="after the brief is confirmed")
    stage.add_argument("--reference", type=Path, metavar="VIDEO",
                       help="instead, after the brief is confirmed: a video to make this one like, through Agent Video")
    stage.add_argument("--concepts", action="store_true", help="check the agent's analysis and concepts, and list them")
    stage.add_argument("--concept", metavar="ID", help="make the chosen concept the storyboard")
    stage.add_argument("--build", action="store_true", help="after the storyboard is confirmed")
    stage.add_argument("--look-at", action="store_true",
                       help="after a build: a sheet of the video for the agent to judge, then its look.json checked")
    stage.add_argument("--render", action="store_true",
                       help="after a build: the project, as the creator left it, as a full-size MP4 beside it")
    stage.add_argument("--direction", action="store_true",
                       help="after the brief is confirmed: the direction round, the next step each time it is run")
    stage.add_argument("--choose", metavar="CARD", help="the creator's choice from the direction's hand")
    stage.add_argument("--reroll", choices=direction.REGISTERS,
                       help="another direction round: plain, safer or bolder")
    stage.add_argument("--pin", metavar="WORDS", help="the creator's own direction, in their words")
    parser.add_argument("--project", metavar="SLUG", help="with --prepare: make the video in projects/<slug>")
    parser.add_argument("--script", type=Path, help="a script the creator wrote")
    # Each may be repeated or take several files; repeated, the files add up.
    parser.add_argument("--footage", type=Path, nargs="+", action="extend", default=[], help="the creator's recordings")
    parser.add_argument("--asset", type=Path, nargs="+", action="extend", default=[], help="images or clips to use")
    parser.add_argument("--music", type=Path, nargs="+", action="extend", default=[], help="music files to choose from")
    parser.add_argument("--look", type=Path, nargs="+", action="extend", default=[],
                        help="LUTs (.cube) to choose the look from")
    parser.add_argument("--language", default="auto", help="spoken language of the footage, or 'auto'")
    parser.add_argument("--open", action="store_true", help="open the project in OpenShot when built")
    parser.add_argument("--budget", type=float, default=0.0, metavar="DOLLARS",
                        help="the most this build may spend on generated pictures and clips (default 0: nothing paid)")
    parser.add_argument("--sample", type=float, metavar="SECONDS",
                        help="with --concept: only its opening scenes, at most this long, for a first look")
    args = parser.parse_args()
    if args.sample and not args.concept:
        parser.error("--sample goes with --concept")
    for stream in (sys.stdout, sys.stderr):     # a hand or a world can hold any script; Windows' code page cannot
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    folder = Path(args.folder)
    try:
        with run_record.job(folder, _job_name(args)):
            if args.prepare:
                missing = [p for p in [args.script, *args.footage, *args.asset, *args.music, *args.look]
                           if p and not p.exists()]
                if missing:
                    raise ProduceError("not found: " + ", ".join(map(str, missing)))
                print(f"\nNext: read {prepare(folder, args.prepare, args.script, args.footage, args.asset, args.music, args.language, args.look, args.project)}")
            elif args.shots:
                print(f"\nNext: read {shots(folder)}")
            elif args.brief:
                first_cut._step("Checking the brief, and each fact on its page")
                for line in check_brief(folder):
                    print(f"    {line}")
                print("\nNext: show the creator the brief, and wait for them to confirm it.")
            elif args.storyboard:
                print(f"\nNext: read {storyboard_request(folder)}")
            elif args.reference:
                if not args.reference.is_file():
                    raise ProduceError(f"not found: {args.reference}")
                print(f"\nNext: have your agent follow {reference_session(folder, args.reference)}, writing "
                      f"analysis.json and concepts.json beside it, then run --concepts.")
            elif args.concepts:
                for concept in reference.concepts(folder):
                    print(f"  {concept['id']}: {concept['title']} - {concept['summary']}")
                print("\nNext: show the creator the concepts, with what the analysis found, and run --concept with "
                      "their choice.")
            elif args.concept:
                path = use_concept(folder, args.concept, args.sample)
                print(f"\nStoryboard: {path} ({f'the opening {args.sample:g}s of ' if args.sample else ''}{args.concept})")
                print("Next: show the creator the storyboard, and wait for them to confirm it before --build.")
            elif args.look_at:
                print(f"\n{look_at(folder)[0]}")
            elif args.render:
                print(f"\nVideo: {render_video(folder)}")
            elif args.direction or args.choose is not None or args.reroll is not None or args.pin is not None:
                brief, inputs = _confirmed_brief(folder), _read(folder, INPUTS_FILE)
                if args.direction:
                    message, path = direction.advance(folder, brief, inputs)
                elif args.choose is not None:
                    path = direction.choose(folder, args.choose)
                    message, path = (f"Direction: {json.loads(path.read_text(encoding='utf-8'))['name']}, in {path}\n"
                                     "Next: run --storyboard."), None
                elif args.reroll is not None:
                    message, path = f"Re-rolled, {args.reroll}.", direction.reroll(folder, args.reroll, brief, inputs)
                else:
                    message, path = "Pinned in the creator's words.", direction.pin(folder, args.pin, brief)
                print(f"\n{message}")
                if path is not None:
                    print(f"Next: read {path}")
            else:
                print(f"\nBuilt: {build(folder, args.open, args.budget)}")
    except (ProduceError, MediaError, TranscriptionError, first_cut.NoSpeechError, voiceover.VoiceError,
            hyperframes.HyperFramesError, TypeLibraryError, TransitionError, ProfileError, generate.GenerateError,
            reference.AgentVideoError, eyes.EyesError, projects.ProjectError, direction.DirectionError, vad.VadError,
            render.RenderError) as e:
        sys.exit(f"\n{e}")


if __name__ == "__main__":
    main()
