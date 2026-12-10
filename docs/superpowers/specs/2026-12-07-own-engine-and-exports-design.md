# Frameflow's own engine: its renderer, its type library, exports to any editor, and an MCP server

**Date:** 2026-12-07 · **Status:** design, for Satwik's approval · **Master plan:** adds phase R to `docs/superpowers/plans/2026-11-27-remaining-work.md`, replaces 4.5.1, and reshapes 3.3, 3.4, 4.1 part 2 and the app's timeline (piece 6) · **Comes from:** the conversation of 2026-11-30 to 2026-12-07 (Satwik: "drop optimizing for openshot rather build and optimize the harness", "shift to font and text libraries instead of using hyperframe", "provide the video file that can be opened in any video editor", "frameflow is just a opensource version of cardboard"), Cardboard's FAQ (learn.usecardboard.com/support/faq, read 2026-12-07), and the Cardboard research `docs/superpowers/specs/2026-11-22-cardboard-research.md`

## Intent

Frameflow is an open-source Cardboard. The product is the harness: the editor-neutral project (the IR), the agent's judgment, the checks, and the libraries. Today the harness leans on OpenShot for more than writing a project. OpenShot's engine renders the preview (`project/preview.py`), draws the frames the picture check reads (`project/look.py`, `project/openshot_frames.py`) and plays the sound the join check listens to (`project/verify_cuts.py`). Every new move has to be written as OpenShot's own keyframes before it can be seen at all. And OpenShot has no library of sounds, looks or type to draw from.

Cardboard shows the other way (its FAQ, 2026-12-07):
- It has its own timeline.
- It renders the video itself, in the browser, in the cloud or locally on a Mac.
- It hands the edit to other editors as files: FCPXML for Final Cut Pro and DaVinci Resolve, and XML for Premiere Pro.
- Its connector in Claude and ChatGPT drives Cardboard itself, not those editors.

Frameflow does the same, open source and local.

## Goals

- **Frameflow renders its own videos** from the IR: the preview, the finished MP4, the frames the picture check reads, and the sound the join check hears. OpenShot is no longer needed to make, check or watch a video.
- **Type comes from a type library**, not HyperFrames. Frameflow ships open-licence fonts and named text styles (a title, a label, a lower third, a product card, word captions), and its renderer draws them.
- **Any editor can open the result.** One export writes Final Cut Pro 7 XML, which Premiere and Resolve both import. Another writes FCPXML, which Final Cut Pro and Resolve import. Anything a file can't describe comes as a rendered layer it places on the timeline.
- **Any agent can drive Frameflow** through a local MCP server: Claude Code, Claude's desktop app, or anything else that speaks MCP.
- **The app gets a timeline** over the IR, so a change can be made by hand as well as in words.

## Non-goals

- **Live connections that drive Premiere or Resolve while they are open.** Checked 2026-12-06 and set aside on Cardboard's example:
  - Resolve's external scripting needs the paid Studio edition since 21.1.
  - Premiere's scripting (UXP) runs only inside a plugin, and can't set a clip's speed.
- **Reading back edits made in Premiere or Resolve.** A later step, once the exports are used.
- **CapCut** (4.5.2): it has no published project format. Later.
- **Removing OpenShot or Shotcut.** Both stay as exports for projects already made with them. They get fixes only, no new features, from motion and type onwards.
- **Generated sound effects, music or voice.** The sound library is files with clear licences. Generation stays an optional paid connector.

## Anti-goals

- **Output that differs from what Frameflow checked.** The preview, the checks and the MP4 all come from one renderer, so what the person watches is what was checked.
- **A font or sound in the library without a licence that allows commercial use and redistribution.** Each one ships with its licence file.
- **An export that silently drops something.** Each export lists what it rendered as a layer and what the target editor will not see, as `unsupported_content` does today.

## Constraints

- **The repository is public and GPLv3.** Every dependency and library item must be compatible.
- **Tests run on CI** on Ubuntu and Windows, without OpenShot, Piper voices, Pillow or the speech model. Renderer tests that need FFmpeg skip without it, as today's media tests do.
- **Everything runs locally and free.** No cloud render.
- **The IR stays the one description.** It is 0.3.0 since motion and type (`project/schema/ir.schema.json`): tracks of clips with source in and out, timeline place, transform (crop, fill, position, keyframed scale, rotation), speed keyframes, effects (a LUT), volume, opacity, fades, and generated cards.
- **Motion and type (4.1 part 1) is built on `new-edits` and not yet committed.** Its IR and storyboard changes stand. Its OpenShot writer and reader become the OpenShot export's.

## Approaches considered

### The renderer

1. **FFmpeg, run from the IR (picked).**
   - **How:** each build becomes one FFmpeg filter graph: `trim` and `setpts` for cuts and speed, `scale`, `crop` and `overlay` with time expressions for position and keyframed size, `lut3d` for a look, `volume`, `afade` and `amix` for sound.
   - **For:** Frameflow already uses FFmpeg everywhere (`project/media.py`). It's free, fast and deterministic, and runs on every platform CI runs.
   - **Against:** keyframes become expressions, which take care to get right. Text needs its own drawing (below).
2. **MLT, Shotcut's engine.** Frameflow already writes MLT (`project/compile_mlt.py`) and runs `melt` (`project/engine_check.py`). It has real keyframes, transitions and filters.
   - **Against:** it ties Frameflow to another editor's engine, the exact problem this design removes. Our MLT writer already refuses speed and some framing. It's one more large binary for people to install.
3. **A frame-by-frame compositor in Python** (decode with FFmpeg, draw each frame with numpy, encode with FFmpeg).
   - **For:** exact control.
   - **Against:** far slower in Python, and more code to own.

### Text

1. **Text drawn to images by Frameflow** (each card or caption as a transparent image or image sequence), then placed by the renderer like any other layer (picked). Fonts are read from the type library. The same images become the rendered layers the exports place, so the text looks the same in every editor.
2. **FFmpeg's `drawtext`.** No extra drawing step, but it handles plates, rounded corners, mixed sizes and entrance motion poorly.
3. **Keep HyperFrames with a font library behind it.** It works today. But it renders through a headless browser, and Satwik chose to move off it.

### The editor handoff

1. **FCP7 XML and FCPXML, with rendered layers (picked):** Cardboard's own pair. FCP7 XML reaches Premiere and Resolve; FCPXML reaches Final Cut and Resolve.
2. **OpenTimelineIO** (the Cardboard research's first idea). Resolve imports it, but Premiere doesn't natively, and Cardboard ships XML instead.
3. **Live connections:** see Non-goals.

## The design

### R1. The renderer

`project/render.py` turns an IR into:
- **an MP4,** at full size or the preview's 540 px short side;
- **frames:** chosen frame numbers, all layers or chosen ones, as PNG;
- **sound:** all tracks, or one track, as WAV.

It covers everything IR 0.3.0 holds:
- cuts;
- layers in track order;
- fill and crop;
- position, and keyframed size with its curves (smooth, linear, hold);
- speed keyframes, using the same source-time maths as `project/motion.py`;
- opacity, and picture and sound fades;
- volume;
- a LUT;
- rendered cards.

These move onto it:
- **the preview** (`preview.render`);
- **the picture check** (`look.report`, which takes frames from the renderer instead of `openshot_frames.py`);
- **the join check** (`verify_joins` gets its sound from the renderer).

The build no longer needs OpenShot installed. `openshot_render.py` and `openshot_frames.py` stay, used only to check the OpenShot export.

**Done when:**
- The existing build and check tests pass on the new renderer.
- A fixed set of IRs (cuts, a punch, a push, a 2× ramp, a LUT, fades, a card over footage, a 9:16 reframe) renders frames that match OpenShot's render of the same IR. The match is measured on this PC, within a tolerance the spec fixes, with OpenShot as the reference while it's still installed.
- A real build of a past run (run 11's outfit clips) passes the picture and join checks on the new renderer.

### R2. The type library

- **What's in it:** a folder of open-licence fonts (SIL Open Font License or similar), each with its licence file, and a file of named text styles. Each style sets the font, weight, size relative to the frame, plate, colour, place and size (the places and sizes motion and type added), and an entrance.
- **The storyboard and directions:** they name a style, and a world can set its own type from the library.
- **The creator's brand font:** the brand kit's font (`brand.schema.json`) still overrides the library's.
- **Drawing:** Frameflow draws each card and caption as a transparent image, or a short image sequence for an entrance, and the renderer places it.
- **Done when:**
  - Every card HyperFrames draws today (the title, the lower caption with its seven places and two sizes, the side and product cards, and word captions) is drawn from a library style.
  - The picture check finds no change in where text sits.
  - HyperFrames is no longer called by the build.

### R3. Exports to any editor

`frameflow export <video> --to premiere|resolve|finalcut|openshot|shotcut` writes the project file beside the video, with a folder of rendered layers.
- **Premiere and Resolve:** FCP7 XML (`xmeml`).
- **Final Cut Pro:** FCPXML, which Resolve can also import.
- **OpenShot and Shotcut:** the writers that exist today.

**What each file describes itself:**
- cuts on tracks;
- position and keyframed size;
- constant speed, and variable speed where the format allows it;
- volume and fades;
- simple crossfades.

**What comes as rendered layers:**
- text, from R2;
- a ramp the format can't hold, rendered as its own clip;
- a look the format can't hold (default: the graded clip rendered; Satwik's call, listed at the end).

**Done when:**
- Each export opens in its editor on this PC, with the cuts, sizes and timing matching Frameflow's render.
- Its list of what was rendered or lost is written beside it.
- Premiere and Resolve are checked by hand, since CI has neither.

### R4. Frameflow as a connector

A local MCP server (stdio) wraps the engine's commands as tools:
- make a video from a prompt;
- show the plan and the storyboard;
- change it in words;
- build;
- look at frames of the result;
- render;
- export.

Like Cardboard's, it checks a change before applying it and verifies the result. The agent thinks; Frameflow does the work. No API key is needed.

**Done when:** Claude Code can make, change and export a video through the server alone, on a scratch copy.

### R5. A timeline in the app

The app's storyboard gains a timeline over the IR: tracks, clips, moves and captions, playing the renderer's preview. Changes made there are written to the IR, and scenes that changed are re-rendered.

The design is shaped with `impeccable`, step by step under Satwik's control. Nothing is saved or built without his confirm, as with every app surface. Remotion's Player isn't used (licence: the Cardboard research §Remotion).

**Done when:** each piece of the UI is approved by Satwik in the real window.

### What else this changes

- **4.1 part 2, transitions and sound:**
  - built on R1;
  - transitions are rendered by Frameflow, and written as crossfades where an export can hold them;
  - sound effects come from a **sound library**: files with licences allowing commercial use and redistribution, tagged by use (whoosh, hit, riser, click), the way R2 holds fonts;
  - the clip-sound decision of 2026-11-29 stands: only a clip with talking keeps its sound, with the music ducked under it.
- **3.3, the limiter:** done by FFmpeg in the renderer (loudness to -14 LUFS), not OpenShot's Compressor. The exports carry the volume levels.
- **3.4, `edit` that keeps more:** `edit` works on the IR first. Reading hand edits back from OpenShot stays as it is, and keeps refusing what it can't read.
- **Phase 6, MP4 export in the app:** R1 makes the MP4. The app only needs the button.

## The order

1. Commit motion and type (4.1 part 1). It's built and reviewed.
2. **R1, the renderer.** Everything after it renders through it.
3. **R2, the type library.** It's the last part of the build that needs a second engine.
4. **4.1 part 2, transitions and sound**, on R1 and R2.
5. **R3, the exports**, after 4.1 part 2, so each writer learns the full set of moves once (the reason 4.5 came after 4.1).
6. **R4, the MCP server.** It only wraps commands that exist by then.
7. **R5, the app's timeline**, alongside the easy-flow work (2.2 and 2.3), which shares its screens.

## Left to the builder

- **The renderer:**
  - how the filter graph is split (one graph, or one per scene and joined);
  - the frame tolerance against OpenShot's render;
  - the preview's encoder settings.
- **Text:** how text is drawn (Pillow, skia-python, or Cairo). Its tests skip on CI without the library, as Pillow's do.
- **The libraries:** the folder layout of the type and sound libraries, and their tag names.
- **The exports:**
  - which XML features each one writes, read from each format's documentation first (`source-driven-development`);
  - the rendered layers' codec (ProRes 4444 or PNG sequence, for transparency).
- **The MCP server:** its tool names and shapes.

## Frameflow's calls, for Satwik to check

- **FFmpeg is the renderer**, not MLT or a Python compositor.
- **Text is drawn to images by Frameflow**, not FFmpeg's `drawtext`. The same images serve the renderer and the exports.
- **FCP7 XML and FCPXML**, not OpenTimelineIO, following Cardboard.
- **A look the export format can't hold arrives as the graded clip rendered.** The other choice: deliver the ungraded clip with the `.cube` file beside it for the creator to apply. That keeps the grade changeable, but the video looks wrong until they do.
- **OpenShot and Shotcut stay as exports, frozen:** fixes only. They are not removed.
- **No live connections to Premiere or Resolve**, and no reading back their edits, for now.
- **The renderer comes before the type library and the exports**, because both use it.
- **Measuring (easy-flow design, 2026-12-03, still for approval) can start at any point.** If that design is approved, it goes before R1, so the switch of renderer is measured.
