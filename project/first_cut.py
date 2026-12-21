#!/usr/bin/env python3
"""Create a first cut: raw video in, editable project out.

    prepare: video -> frame-rate check (normalize VFR to CFR)
                   -> transcript + measured silences
    edit:    an editor decides keep/remove for every span
    build:   edit plan, validated -> IR -> OpenShot project (+ sidecar)
                   -> [captions] -> listen to every cut -> [open in OpenShot]

`--editor shotcut` builds a Shotcut project instead, checked in the MLT engine.
`--captions` adds captions that pop in word by word, on a Captions track.
`--vertical` makes a 9:16 video: the recording fills the frame, and the crop
follows the speaker's face in a few smooth moves. It stays a clip setting the
creator can move in OpenShot.
`--screen <recording>` puts a screen recording made at the same time under the
face, which goes small in the corner of a 16:9 frame (see screen.py).

Two ways to run the edit step:

  API mode (default) - one command; a model is called through the provider
  configured with FRAMEFLOW_PROVIDER / FRAMEFLOW_MODEL and its API key.

      python -m project.first_cut <video> [--brief "..."] [--open]

  Agent mode - no API key; a coding agent you already run (Claude Code,
  OpenCode, ...) acts as the editor. `--prepare` writes edit_request.md with
  the instructions and inputs; the agent writes edit_plan.json; `--build`
  validates it (reporting errors for the agent to fix) and builds the project.

      python -m project.first_cut <video> --prepare [--brief "..."]
      python -m project.first_cut <video> --build [--open]

Every intermediate file is written to the output folder so each step can be
inspected, and the editor's reason for every keep/remove decision is kept.
"""
import argparse
import json
import sys
from pathlib import Path

from project import look, run_record, screen, vad
from project.captions import add as add_captions, runs_from_cut
from project.editor_agent import (
    MIN_AUDIBLE_SECONDS,
    NoSpeechError,
    build_agent_request,
    check_plan,
    ensure_speech,
    propose_edit_plan,
)
from project.editors import DEFAULT, EDITORS, Editor
from project.hyperframes import HyperFramesError
from project.media import TARGET_LUFS, MediaError, analyze, choose_cfr_rate, level_db, loudness, normalize_to_cfr
from project.openshot_template import ProfileError
from project.plan_to_ir import edit_plan_to_ir
from project.providers import ProviderError, get_provider
from project.cutpoints import snap_plan
from project.reconcile import source_key
from project.reframe import crop_keys, face_centres, follow, picture_area
from project.transcribe import (
    MICRO_PAUSE_MIN_SECONDS,
    TranscriptionError,
    build_timing_map,
    transcribe,
)
from project.type_library import TypeLibraryError
from project.verify_cuts import VerificationError, verify_joins

REPO_ROOT = Path(__file__).resolve().parent.parent

TRANSCRIPT_FILE = "transcript.json"
TIMING_FILE = "timing.json"
PLAN_FILE = "edit_plan.json"
FRAMING_FILE = "framing.json"
VERTICAL = (1080, 1920)
REQUEST_FILE = "edit_request.md"


class PlanError(Exception):
    pass


def _write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _step(message: str) -> None:
    print(f"==> {message}", flush=True)
    run_record.mark(message)


def drop_outside_speech(transcript: dict) -> int:
    """Drop the segments no speech region touches: whisper's words over music or silence. How many went."""
    kept = [s for s in transcript["segments"]
            if any(s["start"] < r["end"] and r["start"] < s["end"] for r in transcript["speech"])]
    dropped = len(transcript["segments"]) - len(kept)
    transcript["segments"] = kept
    return dropped


def prepare(video: Path, out_dir: Path, language: str) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)

    _step(f"Checking frame rate of {video.name}")
    info = analyze(video)
    if not info.has_audio:
        # Checked before normalizing, which on a long file is minutes of work
        # that would be thrown away.
        raise NoSpeechError(
            f"{video.name} has no audio track, so there is no speech to edit. Files saved from "
            f"streaming sites are often video-only, with the audio served as a separate stream."
        )
    source = video
    if info.is_vfr:
        fps = choose_cfr_rate(info.measured_fps)
        source = out_dir / f"{video.stem}-cfr{fps}.mp4"
        print(f"    variable frame rate ({info.measured_fps:.2f} fps measured); normalizing to {fps} fps")
        normalize_to_cfr(video, source, fps)
    else:
        print(f"    constant {info.measured_fps:.2f} fps")

    heard = vad.speech(source) if vad.installed() else None
    if heard is not None:   # before transcription, which takes minutes: no talking is refused in seconds
        seconds = sum(r["end"] - r["start"] for r in heard)
        if seconds < MIN_AUDIBLE_SECONDS:
            raise NoSpeechError(f"no usable speech: {seconds:.1f}s of speech in the {round(info.duration_seconds, 3)}s "
                                f"recording. If this clip has no talking, add it as a picture or clip, not as a "
                                f"recording.")

    _step("Transcribing and measuring silences")
    transcript = transcribe(source, language=language)
    if heard is not None:
        transcript["speech"] = heard
        if dropped := drop_outside_speech(transcript):
            print(f"    {dropped} segment(s) over no speech dropped")
    _write_json(out_dir / TRANSCRIPT_FILE, transcript)
    print(f"    {len(transcript['segments'])} segments, {len(transcript['silences'])} silences")
    ensure_speech(transcript)

    _step("Mapping word timings and micro-pauses")
    timing = build_timing_map(source, language=language)
    _write_json(out_dir / TIMING_FILE, timing)
    print(f"    {len(timing['words'])} words, {len(timing['pauses'])} pauses over "
          f"{MICRO_PAUSE_MIN_SECONDS}s")
    return transcript


def load_plan(out_dir: Path, transcript: dict) -> dict:
    """Read an edit plan written by an agent, raising PlanError with everything to fix."""
    path = out_dir / PLAN_FILE
    if not path.exists():
        raise PlanError(f"no edit plan at {path}; write it first (see {out_dir / REQUEST_FILE})")
    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise PlanError(f"{path} is not valid JSON: {e}") from e
    if not isinstance(plan, dict):
        raise PlanError(f"{path} must contain a JSON object")
    problems = check_plan(plan, transcript)
    if problems:
        raise PlanError(f"{path} needs fixing:\n" + "\n".join(problems))
    return plan


def build(video: Path, out_dir: Path, plan: dict, verify: bool = True,
          editor: Editor = EDITORS[DEFAULT], captions: bool = False, vertical: bool = False,
          name: str | None = None, screen_recording: Path | None = None) -> Path:
    name = name or video.stem
    transcript = json.loads((out_dir / TRANSCRIPT_FILE).read_text(encoding="utf-8"))
    source = Path(transcript["source"])
    info = analyze(source)
    kept = sum(d["end"] - d["start"] for d in plan["decisions"] if d["action"] == "keep")
    print(f"    {len(plan['decisions'])} decisions; keeps {kept:.1f}s of {info.duration_seconds:.1f}s")

    timing_path = out_dir / TIMING_FILE
    timing = json.loads(timing_path.read_text(encoding="utf-8")) if timing_path.exists() else None
    if timing:
        _step("Placing cut points in measured pauses")
        plan, notes = snap_plan(plan, timing["pauses"], info.nominal_fps)
        moved = [n for n in notes if n.status == "snapped"]
        print(f"    {len(moved)} of {len(plan['decisions']) - 1} boundaries moved "
              f"(largest {max((abs(n.moved_ms) for n in moved), default=0)}ms)")
        for note in notes:
            if note.status in ("no-pause", "tight", "unchanged"):
                print(f"    ! boundary at {note.planned:.2f}s: {note.detail}")
        _write_json(out_dir / PLAN_FILE, plan)

    # After snapping, so the timestamps match where the cuts actually land.
    unsure = [d for d in plan["decisions"] if d.get("confidence") == "low"]
    if unsure:
        print(f"    {len(unsure)} decision(s) the editor was unsure about:")
        for d in unsure:
            print(f"    ? {d['action']} {d['start']:.2f}-{d['end']:.2f}s: {d['reason']}")

    _step("Building the project")
    ir = edit_plan_to_ir(
        # The declared rate is the exact one (e.g. 30000/1001, not a rounded
        # 30). For a CFR source it matches the measured average by definition.
        plan, source, info.width, info.height, info.nominal_fps,
        "cfr" if source.resolve() == video.resolve() else "normalized_from_vfr", name,
        source_duration=info.duration_seconds,
    )
    if editor.suffix == ".osp":         # Shotcut projects cannot carry a clip's volume yet
        lufs, peak = loudness(source)
        gain = level_db(lufs, peak)
        if gain:
            for clip in ir["tracks"][0]["clips"]:
                clip["volume_db"] = gain
            print(f"    speech at {lufs:.1f} LUFS, set to {lufs + gain:.1f} ({gain:+.1f} dB)"
                  + ("; any louder and its peaks would clip" if lufs + gain < TARGET_LUFS - 0.5 else ""))
    if screen_recording:
        _step(f"Putting your face in the corner of {screen_recording.name}")
        shown = analyze(screen_recording)
        if not shown.has_audio:
            raise MediaError(f"{screen_recording.name} has no sound, so there is no voice to line it up with "
                             f"{source.name} by: record your voice into both")
        if shown.is_vfr:
            fps = choose_cfr_rate(shown.measured_fps)
            print(f"    variable frame rate ({shown.measured_fps:.2f} fps measured); normalizing to {fps} fps")
            screen_recording = normalize_to_cfr(screen_recording, out_dir / f"{screen_recording.stem}-cfr{fps}.mp4", fps)
            shown = analyze(screen_recording)
        shift = screen.offset(source, screen_recording)
        print(f"    lined up by your voice: it was started {abs(shift):.2f}s "
              f"{'before' if shift >= 0 else 'after'} {source.name}")
        screen.lay_out(ir, screen_recording, shift, shown.duration_seconds, (info.width, info.height))
    if vertical:
        _step("Following the face for the vertical crop")
        ir["project"]["width"], ir["project"]["height"] = VERTICAL
        for clip in ir["tracks"][0]["clips"]:
            clip["transform"] = {"fill": True}
        area, centres = picture_area(source), face_centres(source)
        keys = crop_keys(centres, VERTICAL, (info.width, info.height), area)
        _write_json(out_dir / FRAMING_FILE, {"source": source.resolve().as_posix(), "picture_area": list(area),
                                             "keys": keys, "faces": centres})
        moving = follow(ir, keys)
        found = sum(x is not None for _, x in centres)
        print(f"    face found in {found} of {len(centres)} frames sampled; the crop moves "
              f"{(len(keys) - 1) // 2} times, within {moving} clip(s)")
    if captions:
        _step("Drawing word-by-word captions")
        if timing is None:
            print(f"    skipped: no {TIMING_FILE}; run --prepare again")
        else:
            words = {source_key(timing["source"]): timing["words"]}
            print(f"    {add_captions(ir, runs_from_cut(ir, words), out_dir)} lines")
    ir_path = out_dir / "project.ir.json"
    _write_json(ir_path, ir)
    project = editor.compile_file(ir_path, out_dir / f"{name}{editor.suffix}")

    if editor.engine_check:
        _step("Checking the project in the MLT engine")
        if editor.engine_check(project):
            print("    loaded cleanly")
        else:
            print("    melt not found; skipped")

    if verify and timing:
        _step("Listening to every cut")
        try:
            checks = verify_joins(ir, timing)
        except VerificationError as e:
            print(f"    skipped: {e}")
        else:
            suspect = [c for c in checks if not c.ok]
            print(f"    {len(checks) - len(suspect)} of {len(checks)} joins sound clean")
            for check in suspect:
                print(f"    ! {check.summary}")
    if verify:
        look.report(ir)

    return project


def first_cut(video: Path, out_dir: Path, brief: str | None, provider_name: str | None,
              model: str | None, base_url: str | None, language: str,
              verify: bool = True, editor: Editor = EDITORS[DEFAULT], captions: bool = False,
              vertical: bool = False, screen_recording: Path | None = None) -> Path:
    provider = get_provider(provider_name, model, base_url)
    transcript = prepare(video, out_dir, language)

    _step(f"Proposing the edit with {provider.name} / {provider.model}")
    plan = propose_edit_plan(transcript, provider, brief)
    _write_json(out_dir / PLAN_FILE, plan)
    if provider.served_by and provider.served_by != provider.model:
        print(f"    served by {provider.served_by} (fallback)")
    return build(video, out_dir, plan, verify=verify, editor=editor, captions=captions, vertical=vertical,
                 screen_recording=screen_recording)


def _command(video: Path, out: str | None, *flags: str) -> str:
    parts = ["python", "-m", "project.first_cut", f'"{video}"', *flags]
    if out:
        parts += ["--out", f'"{out}"']
    return " ".join(parts)


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a first cut of a raw recording.")
    parser.add_argument("video")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--prepare", action="store_true",
                      help="agent mode: transcribe and write edit_request.md for a coding agent")
    mode.add_argument("--build", action="store_true",
                      help="agent mode: validate edit_plan.json and build the project")
    parser.add_argument("--brief", help="what you want from this cut, e.g. 'tight, under 60 seconds'")
    parser.add_argument("--provider", help="API mode: anthropic (default) or openai; or FRAMEFLOW_PROVIDER")
    parser.add_argument("--model", help="API mode: model id; or FRAMEFLOW_MODEL")
    parser.add_argument("--base-url", help="API mode: OpenAI-compatible endpoint; or FRAMEFLOW_BASE_URL")
    parser.add_argument("--language", default="auto", help="spoken language code, or 'auto'")
    parser.add_argument("--out", help="output folder (default: output/<video name>)")
    parser.add_argument("--editor", choices=sorted(EDITORS), default=DEFAULT,
                        help=f"which editor's project to build (default: {DEFAULT})")
    parser.add_argument("--captions", action="store_true",
                        help="add captions that pop in word by word as they are said")
    parser.add_argument("--vertical", action="store_true",
                        help="make a 9:16 video, the recording filling the frame (OpenShot only)")
    parser.add_argument("--screen", metavar="RECORDING",
                        help="a screen recording made at the same time, with your voice: it fills the frame "
                             "and your face goes small in its corner (OpenShot only)")
    parser.add_argument("--open", action="store_true", help="open the result in the editor")
    parser.add_argument("--no-verify", action="store_true",
                        help="skip listening to each cut and looking at the picture (faster, but a clipped word "
                             "or a black frame can slip through)")
    args = parser.parse_args()

    if args.vertical and args.editor != "openshot":
        parser.error("--vertical needs an OpenShot project for now")
    if args.screen and (args.vertical or args.editor != "openshot"):
        parser.error("--screen makes a 16:9 OpenShot project, so it goes without --vertical and Shotcut")
    video = Path(args.video)
    screen_recording = Path(args.screen) if args.screen else None
    for path in (video, screen_recording):
        if path and not path.exists():
            sys.exit(f"no such file: {path}")
    out_dir = Path(args.out) if args.out else REPO_ROOT / "output" / video.stem
    editor = EDITORS[args.editor]
    # The build the agent is told to run must make the same editor's project.
    editor_flags = ([] if args.editor == DEFAULT else ["--editor", args.editor]) + \
        (["--captions"] if args.captions else []) + (["--vertical"] if args.vertical else []) + \
        (["--screen", f'"{screen_recording}"'] if screen_recording else [])

    try:
        if args.prepare:
            transcript = prepare(video, out_dir, args.language)
            request = out_dir / REQUEST_FILE
            request.write_text(build_agent_request(
                transcript, args.brief, out_dir / PLAN_FILE,
                _command(video, args.out, "--build", *editor_flags),
            ), encoding="utf-8")
            print(f"\nEdit request: {request}")
            print(f"Next: have your agent follow it and write {out_dir / PLAN_FILE}, then run --build.")
            return

        if args.build:
            transcript_path = out_dir / TRANSCRIPT_FILE
            if not transcript_path.exists():
                sys.exit(f"no transcript at {transcript_path}; run with --prepare first")
            transcript = json.loads(transcript_path.read_text(encoding="utf-8"))
            project = build(video, out_dir, load_plan(out_dir, transcript),
                            verify=not args.no_verify, editor=editor, captions=args.captions,
                            vertical=args.vertical, screen_recording=screen_recording)
        else:
            project = first_cut(video, out_dir, args.brief, args.provider, args.model,
                                args.base_url, args.language, verify=not args.no_verify,
                                editor=editor, captions=args.captions, vertical=args.vertical,
                                screen_recording=screen_recording)
    except (NoSpeechError, ProviderError, PlanError, MediaError, TranscriptionError,
            ProfileError, HyperFramesError, TypeLibraryError, vad.VadError) as e:
        sys.exit(f"\nStopped: {e}\nIntermediate files are in {out_dir}")

    print(f"\nFirst cut: {project}")
    if args.open:
        editor.open(project)


if __name__ == "__main__":
    main()
