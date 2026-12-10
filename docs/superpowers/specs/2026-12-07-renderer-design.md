# R1: Frameflow's own renderer

**Date:** 2026-12-07 · **Status:** approved by Satwik, 2026-12-07 ("Approve it") · **Master plan:** step R1 of `docs/superpowers/plans/2026-11-27-remaining-work.md` · **Parent design:** `docs/superpowers/specs/2026-12-07-own-engine-and-exports-design.md`, which compared FFmpeg, MLT and a Python compositor and picked FFmpeg

## Intent

Frameflow should draw every picture and sound it shows or checks itself, from its own project description (the IR), so OpenShot is needed only to open the OpenShot export. Today OpenShot's engine does three jobs:
- **The preview:** `project/preview.py` runs `openshot_render.py --video` at 540 px on the short side.
- **The picture check:** `project/look.py` runs `openshot_frames.py`, which draws chosen layers alone at chosen frames.
- **The join check:** `project/verify_cuts.py`'s `render_osp_audio` runs `openshot_render.py --layer` to get the main track's sound.

On a PC without OpenShot, the preview and the picture check are skipped, so `--look-at`, which reads the preview, can't run at all. And every new move (part 2's transitions, say) has to be written in OpenShot's own terms before anyone can watch it.

## Goals

- **Three renders from an IR:**
  - **a video:** the preview on every build, the full-size MP4 only when asked (Satwik, 2026-12-07);
  - **frames:** chosen moments, with all tracks or only some drawn over black;
  - **sound:** all tracks, or one.
- **Everything the IR holds today is drawn, with the meaning the OpenShot writer (`project/compile_osp.py`) gives it,** so Frameflow's render and the OpenShot export look the same.
- **The preview, the picture check and the join check use this renderer** in `produce`, `first_cut` and `edit`, so the checks look at and listen to exactly what Frameflow rendered.
- **A full-size MP4 on request,** from any Frameflow project.
- **Builds no slower than today.**

## Non-goals

- **Exports to other editors** (R3). The build still writes the OpenShot project, or the Shotcut one with `--editor shotcut`, as today.
- **Drawing text.** HyperFrames still makes the title and caption files, as transparent `.mov`s, until the type library (R2). The renderer lays them over the picture like any other clip.
- **Transitions and sound effects** (4.1 part 2), and the limiter (3.3). They come after R1 and use it.
- **An MP4 button in the app** (phase 6).

## Anti-goals

- **A check that looks at something other than what was rendered.** The frames and sound the checks read come from the same renderer, and the same IR, as the preview.
- **A render that quietly differs from the OpenShot export.** The reference test below compares them.
- **Something in the IR that the renderer skips without saying so.** What it can't draw, it refuses with the clip named, as the OpenShot writer does.

## Constraints

- FFmpeg only, run as a command, as `project/media.py` already runs it (`_find_tool("ffmpeg")`). No new dependency.
- **CI installs FFmpeg** on Ubuntu and Windows (`.github/workflows/ci.yml`), so the renderer's tests run there for real. Tests that need OpenShot keep skipping there.
- Each file keeps its own line endings, and the repository stays free of personal paths.

## The design

### What the renderer is

`project/render.py`, with one error type, `RenderError`, and three functions:

- **`video(ir, out, size=None)`:** an H.264 MP4 with AAC sound, at the project's size or `size` (the preview passes `preview.size(...)`). It's written beside `out` first and moved into place, whole or not at all, as `preview.render` does today.
- **`frames(ir, jobs)`:** each job names a frame number, which tracks to draw by id (`None` for all), and the PNG to write. The chosen tracks are drawn alone over black, as `openshot_frames.py` does today. Frame numbers count from 1, as OpenShot's do, so `look.py`'s own maths (`int(at * fps) + 1`) stays.
- **`sound(ir, out, track=None, rate=..., mono=...)`:** a WAV of every track mixed, or one track alone.

A command renders any Frameflow project at full size:

```
python -m project.render <project.osp | project.mlt | project.ir.json> [--out <file.mp4>]
```

- **An editor's project is read back first** (`parse_osp` or `parse_mlt`), so hand edits that `edit` can read are rendered too. Whatever it can't read is listed (`unsupported_content`) before rendering, so the creator knows the MP4 leaves it out.
- **`produce` gains `--render`,** which renders the built video's project the same way.

### What it draws

Everything in IR 0.3.0 that the OpenShot writer writes, with the same meaning:

- **Tracks:** stacked in IR order, the first at the bottom, over black. Sound comes from every track that has it.
- **Timing:**
  - each clip plays its source from `source_in` at `timeline_start` for `timeline_duration`;
  - frames are counted at the project's rate, as `compile_osp` rounds them (`sec_to_frames`).
- **Framing:**
  - **Without `fill`:** the picture is fitted inside the frame, centred. Outside it, what's on the tracks below shows through, as a face over a screen recording needs.
  - **With `fill`:** it covers the frame, cut at the edges.
  - **`scale`:** sizes the picture against that fitted or covering size.
  - **`position`:** moves its centre by a fraction of the frame's width and height (positive is right and down).
  - **A keyframed `scale`** (a punch or a push) zooms about the point the reframe chose: the offset grows with the size, as `compile_osp._moving` writes it. A single `scale` keeps the offset as given, as `compile_osp._framing` writes it.
  - **A phone clip stored on its side** is drawn the way it plays.
- **Keyframes:** position and size keyframes are read against source seconds.
  - `hold` holds the value until its point;
  - `linear` moves straight;
  - `smooth` follows OpenShot's own ease, with the handles `openshot_template.keyframe` writes (checked against libopenshot's source first).
- **Speed:**
  - played piece by piece, with `motion.py`'s exact timing per straight piece (`motion.timeline_seconds` and `motion.source_after`);
  - the sound of a sped-up or slowed piece is sped or slowed to match;
  - a clip without `speed` plays at 1×.
- **Levels:**
  - `opacity`;
  - picture and sound fades over their seconds at the clip's edges, with OpenShot's ease, shared out as `compile_osp._curve` shares them when they're longer than the clip;
  - `volume_db`.
- **Effects:** a `lut` grades the picture through its `.cube` file at its `intensity`. An empty path means the look is switched off.
- **Rendered cards:** the transparent `.mov`s HyperFrames makes, over what's below them.
- **Refused, with the clip named:**
  - a clip with no source (as `compile_osp._compilable_tracks` refuses it);
  - an effect other than `lut`;
  - `crop` and `rotation`, which nothing in Frameflow writes and the OpenShot writer doesn't write either.

### Where it plugs in

- **`preview.render`** takes the IR and calls `render.video` at the preview's size. `produce` passes the IR it built.
- **`look.check` and `look.report`** take the IR alone and draw their frames with `render.frames`. The tracks to draw are named by id, not by OpenShot's layer numbers. The picture check now runs for Shotcut projects too: today it runs only for OpenShot ones.
- **`verify_joins`** gets the main track's sound from `render.sound`, in place of the editor's `render_audio`. `produce`, `first_cut` and `edit` stop passing one.
- **What becomes unused is removed:**
  - the editors' `render_audio` (`project/editors.py`);
  - `verify_cuts.render_audio` (melt);
  - `render_osp_audio`;
  - `render_track_audio`, which `render.sound` replaces.

  `openshot_render.py` and `openshot_frames.py` stay, used only by the reference test.
- **Nothing in the app changes.** It plays the file `report["preview"]` names, as now.

### How we know it works

1. **On CI, made-up clips checked exactly.** Each test clip is generated by FFmpeg (`lavfi`), its brightness set from its frame number, so a rendered frame says which source frame it shows (as `tests/test_openshot.py`'s ramp test does today). Tones of known pitch and loudness serve for sound. The tests cover:
   - a cut and a gap;
   - a 2× hold ramp and a smooth ramp;
   - a punch, and a push with each curve;
   - fill against fit;
   - a fitted clip at a quarter size moved into a corner;
   - opacity and fades;
   - `volume_db`;
   - a LUT, and a switched-off one;
   - a transparent `.mov` over footage;
   - one track drawn alone;
   - every refusal.

   Positions and sizes are measured on a white bar, as the punch test does today.
2. **On this PC, against OpenShot.** A fixed set of IRs (cuts, a punch, a push, a 2× ramp, a LUT, fades, a card over footage, a 9:16 reframe) is rendered by both Frameflow and OpenShot's engine, with chosen frames compared within a fixed tolerance. These tests skip where OpenShot isn't installed, as its other tests do.
3. **The existing check tests pass** with the IR in place of the project file (`tests/test_look.py`, `tests/test_preview.py` and the join-check tests).
4. **A real build.** Run 11's outfit clips, on a scratch copy:
   - it builds and its preview plays;
   - the picture and join checks pass;
   - `--render` writes the full-size MP4;
   - the build is no slower than the same build today, timed on this PC.

## Left to the builder

- **The filter graph:** one graph for the whole video, or one per stretch of the timeline joined after. Pick it by the real build's time.
- **Encoder settings:** for the preview and the full-size MP4 (H.264, AAC, yuv420p, so every player opens them).
- **The sound filter for speed** (`atempo` pieces or resampling), and the pitch that follows from it. A ramped clip's sound is turned right down under narration, so this is rarely heard.
- **The reference tolerance** against OpenShot, and which frames are compared.
- **How `frames` draws many moments:** in one run of FFmpeg where it can, not one per frame.

## Frameflow's calls, for Satwik to check

- **The render command reads an editor's project back,** so the MP4 includes hand edits `edit` can read, and lists the ones it can't.
- **`crop` and `rotation` are refused,** since nothing writes them. The OpenShot writer drops them today without saying so; that's not changed here.
- **The picture check runs for Shotcut projects too,** since it no longer needs OpenShot.
- **The melt and OpenShot sound renders are removed** once nothing uses them. Shotcut's engine check (`engine_check`) stays, since it checks the Shotcut file itself loads.
