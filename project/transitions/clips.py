"""A cut's transition as a clip of its own, made from the two scenes beside it playing on past the cut.

The clip lies over the cut: its first frame is the scene before as it is there, its last the scene after, so nothing
under it moves. The scenes are drawn by Frameflow's own renderer, with their sizes, looks and speeds.
"""
import hashlib
import json
import os
import tempfile
from pathlib import Path

from project import eyes, motion, render
from project.compile_mlt import sec_to_frames
from project.media import analyze, probe

from . import TransitionError, draw, library

VERSION = 1             # raise it when the same scenes and style would be drawn differently: kept clips are made again
SIDES = ("Titles",)     # with the main track, what a scene is made of


def render_generated(ir: dict, folder: Path, slug: str | None, shots: dict[str, list[float]]) -> list[dict]:
    """Give every `transition` clip without a source its file, in place, kept in `folder`/transitions. `shots` says at
    which seconds each source cuts to a new shot. A row for each: `at`, the second of its cut, its `style`, and
    `why` it is only the simple version, or None. One that cannot be made at all is left out, so a plain cut."""
    fps, rows = ir["project"]["fps"], []
    draw._slow.clear()
    for track in ir["tracks"]:
        for clip in [c for c in track["clips"] if c.get("generator") == "transition" and "source" not in c]:
            style = clip["generator_params"]["style"]
            try:
                source, why = _make(ir, clip, folder / "transitions", slug, shots)
            except Exception as e:      # whatever it is, a video never fails to build because of a transition
                track["clips"].remove(clip)
                why = f"left as a plain cut: {e}"
            else:
                clip.update(source=source.resolve().as_posix(), source_in=0.0, source_out=clip["timeline_duration"])
            cut = sec_to_frames(clip["timeline_start"], fps) + sec_to_frames(clip["timeline_duration"], fps) // 2
            rows.append({"at": round(cut / fps, 6), "style": style, "why": why})
    ir["tracks"] = [t for t in ir["tracks"] if t["clips"] or t["type"] != "transitions"]
    return rows


def _make(ir: dict, clip: dict, folder: Path, slug: str | None, shots: dict) -> tuple[Path, str | None]:
    entry = library.find(clip["generator_params"]["style"], slug)
    if entry is None:
        raise TransitionError(f"there is no transition {clip['generator_params']['style']!r}")
    project, sides = ir["project"], _sides(ir, clip, shots)
    shown = [c for side in sides for t in side["ir"]["tracks"] for c in t["clips"]]
    files = {c["source"] for c in shown} | {e["params"]["path"] for c in shown for e in c.get("effects", [])
                                            if e.get("params", {}).get("path")}
    digest = hashlib.sha256(json.dumps([VERSION, sides, [eyes.stamp(Path(f)) for f in sorted(files)], entry],
                                       sort_keys=True).encode()).hexdigest()[:16]
    proper, simple = folder / f"{digest}.mp4", folder / f"{digest}-simple.mp4"
    if proper.exists():
        return proper, None
    if simple.exists() and draw._no_card:
        return simple, draw.NO_CARD
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        before, after = (_draw(side, Path(tmp) / name) for side, name in zip(sides, ("before", "after")))
        why = draw.movie(before, after, entry, (project["width"], project["height"]), project["fps"],
                         sec_to_frames(clip["timeline_duration"], project["fps"]), simple)
    if why is None:
        os.replace(simple, proper)
    return (simple if why else proper), why


def _sides(ir: dict, clip: dict, shots: dict[str, list[float]]) -> tuple[dict, dict]:
    """The scene before the cut and the one after, each played on past it: an IR of its own, the frames `first` to
    `last` of it to draw, and how many times its first (`lead`) and last (`tail`) is held, to fill the clip."""
    fps = ir["project"]["fps"]
    start, half = sec_to_frames(clip["timeline_start"], fps), sec_to_frames(clip["timeline_duration"], fps) // 2
    cut, sides = start + half, []
    for after in (False, True):
        tracks, edges = [], []
        for track in ir["tracks"]:
            if track is not ir["tracks"][0] and track["id"] not in SIDES:
                continue
            kept = []
            for c in track["clips"]:
                a = sec_to_frames(c["timeline_start"], fps)
                b = a + sec_to_frames(c["timeline_duration"], fps)
                # A clip's edge may round to a frame off the cut.
                if (b > cut + 1 and a < cut + half) if after else (a < cut - 1 and b > cut - half):
                    kept.append(dict(c))
                    if abs((a if after else b) - cut) <= 1:
                        edges.append(kept[-1])
            tracks.append({**track, "clips": kept})
        room = min((_room(c, fps, shots.get(c["source"], []), after) for c in edges), default=0)
        room = min(room, half)
        for c in edges:
            _play_on(c, fps, cut, room, after)
        sides.append({"ir": {**ir, "tracks": tracks}, "first": cut + 1 - (room if after else half),
                      "last": cut + (half if after else room), "lead": half - room if after else 0,
                      "tail": 0 if after else half - room})
    return sides[0], sides[1]


def _room(clip: dict, fps: float, cuts: list[float], after: bool) -> int:
    """How many frames more of its source a clip can show, past its end, or before its start for the scene `after`,
    without reaching the source's own end or another shot."""
    frame = 1 / min(fps, analyze(clip["source"]).nominal_fps or fps)
    if after:
        a, b = max([0.0, *(t + frame for t in cuts if t <= clip["source_in"] + frame)]), clip["source_in"]
    else:
        a, b = clip["source_out"], min([_length(clip["source"]),
                                        *(t for t in cuts if t >= clip["source_out"] - frame)]) - frame
    return int(motion.timeline_seconds(clip.get("speed"), a, b) * fps + 1e-6) if b > a else 0


def _length(source: str) -> float:
    """How long a file's picture is. A .webm or .mkv says it in a tag, and its sound may be longer."""
    video = next(s for s in probe(source)["streams"] if s.get("codec_type") == "video")
    clock = video.get("tags", {}).get("DURATION")
    if "duration" in video or not clock:
        return analyze(source).duration_seconds
    hours, minutes, seconds = clock.split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def _play_on(clip: dict, fps: float, cut: int, room: int, after: bool) -> None:
    """Lengthen a clip to `room` frames past the cut, or start it `room` frames before it, at its own speed."""
    a = sec_to_frames(clip["timeline_start"], fps)
    b = a + sec_to_frames(clip["timeline_duration"], fps)
    speed, source_in = clip.get("speed"), clip["source_in"]
    if after:
        earlier, a = a - (cut - room), cut - room
        if speed:       # the source second from which it plays `earlier` frames up to its own start
            low, high = 0.0, source_in
            for _ in range(50):
                middle = (low + high) / 2
                late = motion.timeline_seconds(speed, middle, source_in) > earlier / fps
                low, high = (middle, high) if late else (low, middle)
            source_in = high
        else:
            source_in = max(0, sec_to_frames(source_in, fps) - earlier) / fps
        clip["timeline_start"] = a / fps
    else:
        b = cut + room
    clip.update(timeline_duration=(b - a) / fps, source_in=source_in,
                source_out=motion.source_after(speed, source_in, (b - a) / fps))


def _draw(side: dict, out: Path) -> Path:
    """A side's frames as raw RGBA, its first or last held where it has no more picture."""
    project, count = side["ir"]["project"], side["last"] - side["first"] + 1
    size = project["width"] * project["height"] * 4
    drawn = render.raw(side["ir"], side["first"], side["last"], [t["id"] for t in side["ir"]["tracks"]],
                       out.with_suffix(".drawn"))
    if drawn.stat().st_size != count * size:
        raise TransitionError("a scene beside it could not be drawn whole")
    with open(drawn, "rb") as frames, open(out, "wb") as file:
        for k in [0] * side["lead"] + list(range(count)) + [count - 1] * side["tail"]:
            frames.seek(k * size)
            file.write(frames.read(size))
    drawn.unlink()
    return out
