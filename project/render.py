"""Frameflow's own renderer: an IR drawn and heard with FFmpeg.

Each clip is read by a `movie` source inside one filter script, so a long video
never meets the length Windows allows a command line. A clip means what the
OpenShot writer (compile_osp.py) makes it mean: tracks stack in IR order over
black, a picture is fitted (or covers, with `fill`) and centred, sized by
`scale` and moved by `position` as fractions of the frame, and frames count at
the project's rate from 1.

    python -m project.render <project.osp | project.mlt | project.ir.json> [--out FILE.mp4]

renders a project, as the creator left it in their editor, to a full-size MP4
beside it.
"""
import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from project.compile_mlt import fps_to_fraction, sec_to_frames
from project import motion
from project.compile_osp import _levels, _to_x
from project.media import MediaError, _find_tool, analyze, probe


# Frames one FFmpeg run draws: each opens its own clips, so a run of many would hold many decoders at once.
FRAMES_A_RUN = 10
# Clips one run of the whole video draws: each open clip holds a decoder, about 110 MiB.
CLIPS_A_RUN = 12


class RenderError(Exception):
    pass


def _arg(value: str) -> str:
    """A value for a filter option, escaped for the option and again for the graph around it."""
    option = "".join("\\" + c if c in "\\:'" else c for c in value)
    return "".join("\\" + c if c in "\\'[],;" else c for c in option)


def _check(ir: dict) -> None:
    """Refuse, by clip, what the renderer cannot draw."""
    for track in ir["tracks"]:
        for clip in track["clips"]:
            if "source" not in clip:
                raise RenderError(f"clip {clip['id']!r} has no source media to draw")
            if sec_to_frames(clip["timeline_duration"], ir["project"]["fps"]) <= 0:
                raise RenderError(f"clip {clip['id']!r} rounds to no frames at {ir['project']['fps']} fps")
            for effect in clip.get("effects", []):
                if effect["type"] != "lut":
                    raise RenderError(f"clip {clip['id']!r}: the {effect['type']!r} effect is not drawn")
            for key in ("crop", "rotation"):
                if key in (clip.get("transform") or {}):
                    raise RenderError(f"clip {clip['id']!r}: {key} is not drawn")


def _start(data: dict) -> float:
    """Where a source's own time starts, from ffprobe's account of it: a .ts or a camera's .MTS counts from its
    clock, not from 0. Never below 0, where an MP4 may put its sound's priming."""
    return max(0.0, float(data["format"].get("start_time", 0)))


def _end_frame(ir: dict) -> int:
    fps = ir["project"]["fps"]
    return max((sec_to_frames(c["timeline_start"], fps) + sec_to_frames(c["timeline_duration"], fps)
                for t in ir["tracks"] for c in t["clips"]), default=0)


def _ease(u: float) -> float:
    """libopenshot's Bezier with the handles the writer gives every point, (0.5, 0) and (0.5, 1): y where x is u."""
    lo, hi = 0.0, 1.0
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if 1.5 * mid * (1 - mid) + mid ** 3 < u else (lo, mid)
    return 3 * mid ** 2 - 2 * mid ** 3


def _value_at(value: float | list[dict], t: float) -> float:
    """A number, or IR keyframes read at t, in the keys' own unit. A stretch follows its later key's curve,
    as libopenshot does: hold keeps the earlier value, linear is straight, smooth (the default) eases."""
    if not isinstance(value, list):
        return value
    keys = sorted(value, key=lambda k: k["at"])
    if t <= keys[0]["at"]:
        return keys[0]["value"]
    for a, b in zip(keys, keys[1:]):
        if t < b["at"]:
            curve, u = b.get("curve", "smooth"), (t - a["at"]) / (b["at"] - a["at"])
            if curve == "hold":
                return a["value"]
            return a["value"] + (b["value"] - a["value"]) * (_ease(u) if curve == "smooth" else u)
    return keys[-1]["value"]


def _expression(points: list[tuple[float, float]]) -> str:
    """Points one frame apart, (timeline second, value), as an FFmpeg expression in t, straight between
    them, with no piece where the value runs straight on: the first value before, the last after."""
    kept = [p for i, p in enumerate(points)
            if i in (0, len(points) - 1) or abs(2 * p[1] - points[i - 1][1] - points[i + 1][1]) > 1e-9]
    if all(v == kept[0][1] for _, v in kept):
        return f"{kept[0][1]:.10g}"
    pieces = list(zip(kept, kept[1:]))

    def tree(lo: int, hi: int) -> str:     # halves the pieces, so the nesting stays shallow however many there are
        if hi - lo == 1:
            (a, va), (b, vb) = pieces[lo]
            return f"({va:.10g}+{(vb - va) / (b - a):.10g}*(t-{a:.10g}))"
        mid = (lo + hi) // 2
        return f"if(lt(t,{pieces[mid][0][0]:.10g}),{tree(lo, mid)},{tree(mid, hi)})"
    # One flat sum of a piece a frame is more than FFmpeg's parser takes past about a hundred pieces.
    return (f"if(lt(t,{kept[0][0]:.10g}),{kept[0][1]:.10g},"
            f"if(gte(t,{kept[-1][0]:.10g}),{kept[-1][1]:.10g},{tree(0, len(pieces))}))")


def _timeline(speed: list[dict] | None, base: float, half: float) -> str:
    """setpts' expression in T, a source frame's time: the timeline seconds from the clip's start at which
    that frame becomes the nearest one, i.e. how long `base` to half a source frame before it plays,
    piece by piece with motion's own timing (a constant piece is straight, a changing one a logarithm)."""
    pieces, spent, plays = list(motion._segments(speed, base, math.inf)), 0.0, []
    for a, b, va, vb in pieces:
        k, s = (vb - va) / (b - a), f"(T-{a + half:.10g})"
        plays.append(f"{spent:.10g}+" + (f"{s}/{va:.10g}" if abs(k) < 1e-12 else f"log(1+{k / va:.10g}*{s})/{k:.10g}"))
        spent += motion._piece_time(a, b, va, vb) if math.isfinite(b) else 0.0
    # Nested ifs, since FFmpeg evaluates only the branch taken: a log piece outside its stretch is NaN.
    expression = plays[-1]
    for (_, b, _, _), play in zip(reversed(pieces[:-1]), reversed(plays[:-1])):
        expression = f"if(lt(T,{b + half:.10g}),{play},{expression})"
    return expression


# A `movie` source in a filter script is not turned as FFmpeg's own inputs are; the angle counts anticlockwise.
_TURN = {90: "transpose=cclock,", 180: "hflip,vflip,", 270: "transpose=clock,"}


def _picture(clip: dict, info, start: float, size: tuple[int, int], fps: float, label: str,
             first: int) -> tuple[str, str]:
    """(the chain that makes the clip's picture, its overlay onto the frame below) at `size`, read from just
    before the project frame `first` (counted from 1), with the source's own time counted from `start`."""
    width, height = size
    shown_w, shown_h = (info.height, info.width) if info.rotation % 180 else (info.width, info.height)
    transform = clip.get("transform") or {}
    cover = (max if transform.get("fill") else min)(width / shown_w, height / shown_h)
    position = transform.get("position", {})
    zooming = isinstance(transform.get("scale"), list)     # a keyframed size moves the offset with it

    num, den = fps_to_fraction(fps)
    start_f, length_f = sec_to_frames(clip["timeline_start"], fps), sec_to_frames(clip["timeline_duration"], fps)
    in_f = sec_to_frames(clip["source_in"], fps)
    speed = clip.get("speed")
    to_x = _to_x(clip, in_f, fps) if speed else (lambda x: x)

    def frames(value):      # keyframes at the clip frames, counted from 1, OpenShot reads them at
        return [{**k, "at": to_x(round(k["at"] * fps) + 1)} for k in value] if isinstance(value, list) else value

    scale, x_off, y_off = (frames(v) for v in (transform.get("scale", 1.0), position.get("x", 0.0),
                                                position.get("y", 0.0)))
    alpha = [{"at": p["co"]["X"], "value": p["co"]["Y"]} for p in _levels(clip, in_f, length_f, fps)["alpha"]["Points"]]
    w, h, x, y, a = [], [], [], [], []
    for k in range(length_f):
        t, n = (start_f + k) * den / num, in_f + 1 + k
        s = _value_at(scale, n)
        w.append((t, max(1, round(shown_w * cover * s))))
        h.append((t, max(1, round(shown_h * cover * s))))
        grow = s if zooming else 1.0
        x.append((t, round((width - w[-1][1]) / 2 + _value_at(x_off, n) * grow * width)))
        y.append((t, round((height - h[-1][1]) / 2 + _value_at(y_off, n) * grow * height)))
        a.append((t, _value_at(alpha, n)))

    # Each project frame shows the source frame nearest its moment, halves up, as OpenShot rounds its time
    # curve: a source frame is timed from half a frame before it, and fps rounds up (less a hair, for ties).
    # fps drops its last slot when the source ends there, so the last frame is cloned once (enable hides it).
    base, half = (clip["source_in"] if speed else in_f / fps), 0.5 / info.nominal_fps
    end = motion.source_after(speed, base, length_f / fps)
    # Read from a second before the frame `first` shows, so a frame a variable-rate recording holds across a
    # gap is there to hold. ponytail: a gap over a second draws black at a window's start; widen it if one does.
    begin = max(base, motion.source_after(speed, base, max(0, first - 1 - start_f) / fps) - 1.0)
    chain = (f"movie=filename={_arg(Path(clip['source']).as_posix())}:seek_point={max(0.0, begin - 2 * half):.6f},"
             f"setpts=PTS-{start:.6f}/TB,trim=start={max(0.0, begin - half):.6f}:end={end + half:.6f},settb=AVTB,"
             f"setpts='({start_f * den / num:.10g}+{_timeline(speed, base, half)}-0.00001)/TB',"
             f"tpad=stop=1:stop_mode=clone,fps={num}/{den}:round=up,{_TURN.get(info.rotation % 360, '')}format=yuva420p")
    for n, effect in enumerate(clip.get("effects", [])):
        look, intensity = effect["params"].get("path", ""), effect["params"].get("intensity", 1.0)
        if not look:        # an empty path is the look switched off
            continue
        grade = f"lut3d=file={_arg(Path(look).as_posix())}"
        if intensity >= 1.0:
            chain += f",format=gbrap,{grade},format=yuva420p"
        else:
            chain += (f",format=gbrap,split[{label}o{n}][{label}g{n}];[{label}g{n}]{grade}[{label}l{n}];"
                      f"[{label}l{n}][{label}o{n}]blend=all_mode=normal:all_opacity={intensity:.10g},format=yuva420p")
    # After the looks: blend crashes FFmpeg when its frames change size, as a zoom's do.
    chain += f",scale=w='round({_expression(w)})':h='round({_expression(h)})':eval=frame"
    if len({v for _, v in a}) > 1:
        # The alpha changes frame by frame: each change is sent to lutyuv half a frame before its frame.
        changes = ";".join(f"{t - 0.5 * den / num:.10g} lutyuv@{label} a val*{v:.10g}"
                           for (_, before), (t, v) in zip(a, a[1:]) if v != before)
        chain += f",sendcmd=c='{changes}',lutyuv@{label}=a=val*{a[0][1]:.10g}"
    elif a[0][1] != 1.0:
        chain += f",lutyuv=a=val*{a[0][1]:.10g}"
    # Half a frame's margin each side: FFmpeg's t is pts times a rounded 1/fps, a hair off the frame's moment.
    enable = f"between(t,{(start_f - 0.5) * den / num:.6f},{(start_f + length_f - 0.5) * den / num:.6f})"
    return (f"{chain}[{label}]",
            f"overlay=x='round({_expression(x)})':y='round({_expression(y)})':eof_action=pass:enable='{enable}'")


def _graph(ir: dict, size: tuple[int, int], tracks: list[str] | None, window: tuple[int, int], tag: str = "",
           infos: dict | None = None) -> str:
    """The filter script drawing `tracks` (every picture track when None) at `size` for the frames `window`
    (first, last), counted from 1, from the clips that cover them, ending in [<tag>out] timed from 0. `infos`
    keeps each source's analysis between calls."""
    _check(ir)
    fps = ir["project"]["fps"]
    num, den = fps_to_fraction(fps)
    first, last = window
    # setpts in color's own time base, a frame a unit: exact.
    lines = [f"color=c=black:s={size[0]}x{size[1]}:r={num}/{den}:d={(last - first + 1) * den / num:.6f},"
             f"setpts=PTS+{first - 1},format=yuv420p[{tag}b0]"]
    infos, below = {} if infos is None else infos, f"{tag}b0"
    for track in ir["tracks"]:
        if track["type"] == "audio" or (tracks is not None and track["id"] not in tracks):
            continue
        for clip in sorted(track["clips"], key=lambda c: c["timeline_start"]):
            start_f = sec_to_frames(clip["timeline_start"], fps)
            if not start_f < last or start_f + sec_to_frames(clip["timeline_duration"], fps) < first:
                continue
            if clip["source"] not in infos:
                try:
                    data = probe(clip["source"])
                    # A sound file, or one whose only picture is its cover, has nothing to draw.
                    drawn = any(s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
                                for s in data["streams"])
                    infos[clip["source"]] = (analyze(clip["source"]), _start(data)) if drawn else None
                except (MediaError, OSError, subprocess.SubprocessError, KeyError, ValueError) as e:
                    raise RenderError(f"clip {clip['id']!r}: cannot read {clip['source']}: {e}") from e
            if infos[clip["source"]] is None:
                continue
            n = len(lines)
            chain, overlay = _picture(clip, *infos[clip["source"]], size, fps, f"{tag}v{n}", first)
            lines += [chain, f"[{below}][{tag}v{n}]{overlay}[{tag}b{n}]"]
            below = f"{tag}b{n}"
    lines.append(f"[{below}]setpts=PTS-STARTPTS[{tag}out]")
    return ";\n".join(lines)


def _tempo(speed: float) -> str:
    """atempo filters playing sound `speed` times as fast, chained below atempo's floor of 0.5."""
    if abs(speed - 1.0) < 1e-9:
        return ""
    halves = 0
    while speed * 2 ** halves < 0.5:
        halves += 1
    return ",atempo=0.5" * halves + f",atempo={speed * 2 ** halves:.10g}"


def _heard(clip: dict, fps: float, rate: int, layout: str, label: str, start: float) -> list[str]:
    """The lines making a clip's sound, at the project's moment and length, as [label], with the source's own
    time counted from `start`."""
    num, den = fps_to_fraction(fps)
    start_f, length_f = sec_to_frames(clip["timeline_start"], fps), sec_to_frames(clip["timeline_duration"], fps)
    in_f, speed = sec_to_frames(clip["source_in"], fps), clip.get("speed")
    base = clip["source_in"] if speed else in_f / fps
    pieces = list(motion._segments(speed, base, motion.source_after(speed, base, length_f / fps)))
    lines = [f"amovie=filename={_arg(Path(clip['source']).as_posix())}:seek_point={max(0.0, base - 0.1):.6f},"
             f"asetpts=PTS-{start:.6f}/TB,atrim=start={base:.10g}:end={pieces[-1][1]:.10g},asetpts=PTS-STARTPTS,"
             f"aformat=sample_fmts=fltp:sample_rates={rate}:channel_layouts={layout}"]
    # Each straight piece of a speed is played at its mean speed, keeping its pitch.
    tempos = [_tempo((b - a) / motion._piece_time(a, b, va, vb)) for a, b, va, vb in pieces]
    if len(pieces) > 1:
        lines[0] += f",asplit={len(pieces)}" + "".join(f"[{label}p{i}]" for i in range(len(pieces)))
        lines += [f"[{label}p{i}]atrim=start={a - base:.10g}:end={b - base:.10g},asetpts=PTS-STARTPTS{tempo}"
                  f"[{label}q{i}]" for i, ((a, b, _, _), tempo) in enumerate(zip(pieces, tempos))]
        lines.append("".join(f"[{label}q{i}]" for i in range(len(pieces))) + f"concat=n={len(pieces)}:v=0:a=1")
    else:
        lines[0] += tempos[0]
    gain = [{"at": p["co"]["X"], "value": p["co"]["Y"]} for p in _levels(clip, in_f, length_f, fps)["volume"]["Points"]]
    levels = [(k * den / num, _value_at(gain, in_f + 1 + k)) for k in range(length_f)]
    if len({v for _, v in levels}) > 1:     # in 10 ms frames, so a fade moves smoothly
        lines[-1] += f",asetnsamples=n={rate // 100}:p=0,volume='{_expression(levels)}':eval=frame"
    elif levels[0][1] != 1.0:
        lines[-1] += f",volume={levels[0][1]:.10g}"
    samples = round(length_f * den / num * rate)
    lines[-1] += (f",apad=whole_len={samples},atrim=end_sample={samples},"
                  f"adelay=delays={round(start_f * den / num * rate)}S:all=1[{label}]")
    return lines


def _sound_graph(ir: dict, track: str | None, rate: int, mono: bool) -> str:
    """The filter script mixing every track's sound (or `track`'s alone) over silence, ending in [aout]."""
    _check(ir)
    fps, layout = ir["project"]["fps"], "mono" if mono else "stereo"
    num, den = fps_to_fraction(fps)
    lines = [f"anullsrc=r={rate}:cl={layout},atrim=end_sample={round(max(_end_frame(ir), 1) * den / num * rate)}[a0]"]
    labels, sounding = ["a0"], {}
    for t in ir["tracks"]:
        if track is not None and t["id"] != track:
            continue
        for clip in t["clips"]:
            if clip["source"] not in sounding:
                try:
                    data = probe(clip["source"])
                    sounding[clip["source"]] = (_start(data) if any(s.get("codec_type") == "audio"
                                                                    for s in data["streams"]) else None)
                except (MediaError, OSError, subprocess.SubprocessError, KeyError, ValueError) as e:
                    raise RenderError(f"clip {clip['id']!r}: cannot read {clip['source']}: {e}") from e
            if sounding[clip["source"]] is not None:
                labels.append(f"a{len(labels)}")
                lines += _heard(clip, fps, rate, layout, labels[-1], sounding[clip["source"]])
    lines.append("".join(f"[{label}]" for label in labels) +
                 f"amix=inputs={len(labels)}:duration=first:normalize=0:dropout_transition=0[aout]")
    return ";\n".join(lines)


def _run(args: list[str], script: str | None = None) -> subprocess.CompletedProcess:
    """Run FFmpeg on `args`, with `script` as its filter graph, read from a file, when there is one."""
    with tempfile.TemporaryDirectory() as tmp:
        graph = []
        if script is not None:
            graph = ["-/filter_complex", str(Path(tmp) / "graph.txt")]
            Path(graph[1]).write_text(script, encoding="utf-8")
        try:
            result = subprocess.run([_find_tool("ffmpeg"), "-v", "error", "-y", *graph, *args],
                                    capture_output=True, text=True, errors="replace", timeout=3600)
        except (MediaError, subprocess.SubprocessError, OSError) as e:
            raise RenderError(f"FFmpeg could not render: {e}") from e
    if result.returncode != 0:
        raise RenderError(f"FFmpeg could not render: {result.stderr[-2000:]}")
    return result


def frames(ir: dict, jobs: list[dict]) -> None:
    """Draw each job's frame (counted from 1) of the chosen tracks (by id; None for all) over black to its PNG.
    Each is drawn from only the clips that cover it, so the cost is the frames, not the video's length."""
    size = (ir["project"]["width"], ir["project"]["height"])
    infos: dict = {}
    for at in range(0, len(jobs), FRAMES_A_RUN):
        chunk = jobs[at:at + FRAMES_A_RUN]
        with tempfile.TemporaryDirectory() as tmp:
            _run([arg for i in range(len(chunk))
                  for arg in ("-map", f"[j{i}out]", "-fps_mode", "passthrough", "-frames:v", "1", f"{tmp}/{i}.png")],
                 ";\n".join(_graph(ir, size, job["tracks"], (job["frame"], job["frame"]), f"j{i}", infos)
                             for i, job in enumerate(chunk)))
            for i, job in enumerate(chunk):
                drawn = Path(tmp) / f"{i}.png"
                if not drawn.exists():
                    raise RenderError(f"FFmpeg drew no frame {job['frame']}")
                Path(job["out"]).write_bytes(drawn.read_bytes())


def raw(ir: dict, first: int, last: int, tracks: list[str], out: Path) -> Path:
    """The frames `first` to `last` (counted from 1) of the chosen tracks over black, as raw RGBA."""
    _run(["-map", "[out]", "-frames:v", str(last - first + 1), "-pix_fmt", "rgba", "-f", "rawvideo", str(out)],
         _graph(ir, (ir["project"]["width"], ir["project"]["height"]), tracks, (first, last)))
    return out


def sound(ir: dict, out: Path | str, track: str | None = None, rate: int = 48000, mono: bool = False) -> Path:
    """A WAV of every track's sound mixed, or one track's alone, as long as the video."""
    _run(["-map", "[aout]", "-c:a", "pcm_s16le", str(out)], _sound_graph(ir, track, rate, mono))
    return Path(out)


def _stretches(ir: dict) -> list[tuple[int, int]]:
    """The video's frames, counted from 1, as windows (first, last), each drawn from at most CLIPS_A_RUN clips,
    or from those covering its first frame when more do."""
    fps = ir["project"]["fps"]
    spans = sorted((sec_to_frames(c["timeline_start"], fps) + 1,
                    sec_to_frames(c["timeline_start"], fps) + sec_to_frames(c["timeline_duration"], fps))
                   for t in ir["tracks"] if t["type"] != "audio" for c in t["clips"])
    end, windows, first = max(_end_frame(ir), 1), [], 1
    while first <= end:
        count, last = sum(a <= first <= b for a, b in spans), end
        for a, _ in spans:
            if a > first:
                count += 1
                if count > CLIPS_A_RUN:
                    last = a - 1
                    break
        windows.append((first, last))
        first = last + 1
    return windows


def video(ir: dict, out: Path | str, size: tuple[int, int] | None = None) -> Path:
    """The IR as an H.264 MP4 with AAC sound at `size` (the project's when None), whole or not at all. The
    picture is drawn a stretch at a time, so no run holds more than CLIPS_A_RUN clips open."""
    size = size or (ir["project"]["width"], ir["project"]["height"])
    out = Path(out)
    _check(ir)
    if os.path.normcase(out.resolve()) in {os.path.normcase(Path(c["source"]).resolve())
                                           for t in ir["tracks"] for c in t["clips"]}:
        raise RenderError(f"{out} is one of the project's own clips; Frameflow will not write over it")
    part = out.with_suffix(".part.mp4")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            infos, pieces = {}, []
            for first, last in _stretches(ir):
                pieces.append(Path(tmp) / f"{len(pieces)}.mp4")
                _run(["-map", "[out]", "-frames:v", str(last - first + 1), "-c:v", "libx264", "-preset", "veryfast",
                      "-crf", "20", "-pix_fmt", "yuv420p", str(pieces[-1])],
                     _graph(ir, size, None, (first, last), infos=infos))
            listing = Path(tmp) / "pieces.txt"
            listing.write_text("".join("file '" + p.as_posix().replace("'", "'\\''") + "'\n" for p in pieces),
                               encoding="utf-8")
            _run(["-f", "concat", "-safe", "0", "-i", str(listing), "-i", str(sound(ir, Path(tmp) / "sound.wav")),
                  "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                  "-movflags", "+faststart", str(part)])
        os.replace(part, out)
    finally:
        part.unlink(missing_ok=True)
    return out


def project_video(project: Path | str, out: Path | str | None = None) -> Path:
    """A project file as a full-size MP4: `out`, or `<stem>.mp4` beside it when nothing is there yet. An .osp or
    .mlt is read back as the creator left it, and what reading it back leaves out is printed first, each with `!`."""
    from project.editors import PARSE_ERRORS, editor_for      # editors -> verify_cuts -> render: imported here
    project = Path(project)
    ir_file = project.name.endswith(".ir.json")
    if out is None:
        # What is there may be the creator's own export, or the recording itself: first_cut names a project after it.
        out = project.with_name(f"{project.name[:-len('.ir.json')] if ir_file else project.stem}.mp4")
        if out.exists():
            raise RenderError(f"{out} is already there; name it with --out to write over it, or name another file")
    try:
        if ir_file:
            ir = json.loads(project.read_text(encoding="utf-8"))
        else:
            editor = editor_for(project)
            for item in editor.unsupported_content(project):
                print(f"    ! {item}")
            ir = editor.parse(project)
    except (OSError, ValueError, *PARSE_ERRORS) as e:
        raise RenderError(f"cannot read {project.name}: {e}") from e
    return video(ir, out)


def main() -> None:
    from project.editors import PARSE_ERRORS
    parser = argparse.ArgumentParser(description="Render a Frameflow project to a full-size MP4.")
    parser.add_argument("project", type=Path, help="an .osp (OpenShot), .mlt (Shotcut) or .ir.json")
    parser.add_argument("--out", type=Path, metavar="FILE.mp4", help="where to write it; beside the project by default")
    args = parser.parse_args()
    try:
        print(f"Rendered: {project_video(args.project, args.out)}")
    except (RenderError, MediaError, ValueError, OSError, *PARSE_ERRORS) as e:
        sys.exit(f"render: {e}")


if __name__ == "__main__":
    main()
