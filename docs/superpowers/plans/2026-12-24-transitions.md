# Transitions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every cut in a new storyboard has a chosen transition, drawn from an open-source library as a short clip over the cut, and every picture scene says how its camera moves.

**Architecture:** A new package, `project/transitions/`, holds the library (`library/transitions/`), draws a transition on the graphics card in a process of its own, and falls back to FFmpeg's `xfade`. `build_ir` places source-less `transition` clips on a `Transitions` track, and `_build` turns them into files after titles are drawn, using Frameflow's own renderer for both sides. The storyboard's schema, checks and request ask for a choice at every cut.

**Tech Stack:** Python 3.13, `skia-python` 138.0 (already required), `glfw` 2.11.1 (new), FFmpeg, `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-24-transitions-and-sound-design.md`, Part A, with "How they come to be used" and the parts of "Checking it" about transitions. Parts B, C and D have their own plans.

## Before Task 1

- Make a branch `transitions` from `master` (`ae1b4ab`), and commit the spec and this plan:

```bash
git add docs/superpowers/specs/2026-12-24-transitions-and-sound-design.md docs/superpowers/plans/2026-12-24-transitions.md
git commit -m "Design transitions, sound and online sources, and plan the transitions" -- docs/superpowers/specs/2026-12-24-transitions-and-sound-design.md docs/superpowers/plans/2026-12-24-transitions.md
```

## Global Constraints

- "A video that fails to build because of its transitions" is an anti-goal. Whatever goes wrong with one at build time ends in the fallback or a plain cut, and a printed line.
- "Scene lengths, narration and beat cuts don't move."
- "Drawing runs in a process of its own with a time limit." The limit is 60 s for each transition.
- Two downloads, each only with Satwik's OK: `glfw` 2.11.1 from PyPI (MIT, 0.6 MB on Windows), and the gl-transitions files from GitHub at commit `938f483816ad85bfb93d5ea20201e9be211f3d07` (1.65 MB). Downloaded files are data: nothing in them is run on this PC except as a shader through Skia.
- Nothing but `glfw` is added to `requirements.txt`.
- No test needs a graphics card, a network or OpenShot. A test that does skips by itself where there is none, and CI has none.
- The repository is public: no personal path in code, tests, fixtures or commit messages.
- English text only.
- No real agent, model or key runs without Satwik's OK.
- Each edited file keeps its line endings, because the tree mixes CRLF and LF. New files are LF.
- One test file runs as `python -m unittest discover -s tests -p "test_<name>.py"`. The whole suite is slow: run it in the background, or split by file and in parallel.
- Commits are made by path, in the repository's plain style, with no Co-Authored-By or AI-credit line. No push.

## Review Focus

1. **A scene with nothing left past its end** (an image, a title, a clip played to its last frame) holds its last frame through the transition. No black flash. (Task 4)
2. **Scenes changed in the app after the storyboard was written** (moved, deleted, added, B-roll put over a cut) still build. A transition that no longer fits becomes a plain cut with a printed line. (Task 5)
3. **A person's own `.glsl` that is broken or never finishes** gives the fallback and names the file. The build goes on. (Task 2)
4. **Very short scenes**, as on a fast beat, get a shorter transition, and a plain cut when it would be under 4 frames. (Task 5)
5. **A clip file replaced under the same name** gets its transitions drawn again, not the kept ones. (Task 4)

## Rulings

Where the spec leaves a choice, or the code asks for one:

- **Shape.** A scene's `transition` is always an object, `{"style": "cut"}` or `{"style": "whip-left", "seconds": 0.4}`. Its `sound` comes with Part B.
- **Limits bind the thinker, not the person.** Completeness and limits are checked on a thinker's answer. A build only prints them. Otherwise deleting a scene in the app could make a video unbuildable.
- **The per-video choice** from Part D is a storyboard field now, `transitions`: `all` (when absent), `simple` or `none`. With `simple`, a styled one becomes a plain cut.
- **Title scenes in a video with an overlay** stay on `Graphics`, above the overlay, as today. The cuts beside them are plain, since a transition there would sit under the title.
- **Images.** `"moves": []` on an image holds it still. With no `moves` at all it keeps today's slow push, so older storyboards don't change.
- **After an edit to a finished video** (`project.edit`), a transition moves with its cut when both sides still meet there, and goes otherwise.
- **The IR becomes 0.5.0**, as earlier additions raised it.

## File Structure

| File | Responsibility |
|---|---|
| `library/transitions/shaders/*.glsl` | The 495 collection files that convert, unchanged |
| `library/transitions/catalog.json` | The commit, and the checked set |
| `library/transitions/LICENSE`, `BSD.txt` | MIT for the collection; the two BSD licences, naming their files and authors |
| `project/transitions/__init__.py` | `LIBRARY_DIR`, `TransitionError` |
| `project/transitions/library.py` | Which styles there are, and turning GLSL into Skia's language |
| `project/transitions/draw.py` | Two pictures and a progress in, frames out: the graphics card, the child process, the fallback |
| `project/transitions/clips.py` | The two sides of a cut from an IR, and the kept clip |
| `project/transitions/__main__.py` | `draw JOB.json` (the child) and `sheet A.png B.png` |

---

### Task 1: The library

**Files:**
- Create: `library/transitions/` (as above), `project/transitions/__init__.py`, `project/transitions/library.py`
- Test: `tests/test_transitions.py` (new)

**Interfaces:**
- Produces:
  - `load(slug: str | None = None) -> dict[str, dict]`: the checked set, plus the `.glsl` files in `projects.PROJECTS_DIR / slug / "transitions"` by file name. Own files get `{"group": "own", "seconds": 0.5, "fallback": "fade", "description": "The creator's own", "tags": []}`. A name the library has raises `TransitionError`, worded as `styles.load` words it.
  - `find(name: str, slug: str | None = None) -> dict | None`: the entry from `load`, or one for a collection file of that exact name (`group` `"collection"`, 0.5 s, fallback `fade`), or None. Every returned entry also has `"glsl"`, the file's text. A name must match `^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$`, so none can be a path.
  - `styled(entry: dict) -> bool`: `entry["group"] != "simple"`.
  - `convert(glsl: str, params: dict[str, str] | None = None) -> str`: the source in Skia's language. `params` replaces a uniform's default, as GLSL text.

A catalog entry is `{"shader", "params", "group", "seconds", "fallback", "description", "tags", "sound"}`. `tags` come from `calm`, `energetic`, `playful`, `tech`, `cinematic`. `sound` is one of `whoosh`, `hit`, `riser`, `click`, `texture`, `none`, for Part B. `fallback` is an `xfade` name. The candidates, all seen on real frames on 2026-12-24:

| Group | Id = shader (params), seconds, fallback |
|---|---|
| simple | `crossfade` = Fade, 0.5, fade · `dip-to-black` = FadeColor, 0.6, fadeblack · `dip-to-white` = FadeColor (`color` `vec4(1.0)`), 0.6, fadewhite · `blur` = DefocusBlur, 0.5, hblur · `film-dissolve` = FilmDissolve, 0.6, fade · `fade-through-grey` = FadeGrayscale, 0.6, fadegrays |
| whip | `whip-left` = WhipPan, 0.35, smoothleft · `whip-right` = WhipPan (`direction` `vec2(1.0, 0.0)`), 0.35, smoothright · `whip-up` = WhipTilt, 0.35, smoothup · `whip-down` = WhipTilt (`down` `true`), 0.35, smoothdown · `whip-spin` = WhipSpin, 0.4, radial · `roll` = TangentMotionBlur, 0.45, radial · `camera-shake` = CameraShake, 0.4, fadefast |
| zoom | `zoom-blur` = CrossZoom, 0.45, zoomin · `zoom-through` = SimpleZoom, 0.45, zoomin · `fisheye` = Fisheye, 0.5, zoomin · `warp-speed` = WarpSpeed, 0.6, zoomin |
| slide | `push-left`, `push-right`, `push-up`, `push-down` = DirectionalEased (`direction` one unit that way), 0.45, slideleft, slideright, slideup, slidedown · `lens-push-left` = LensPush, 0.45, smoothleft · `lens-push-right` = LensPush (`direction` `vec2(1.0, 0.0)`), 0.45, smoothright · `stretch-slide` = StretchSlide, 0.45, slideleft · `echo-slide` = EchoSlide, 0.5, slideleft · `slices` = ParallaxSlices, 0.6, hlslice |
| light | `light-streaks` = LightStreaks, 0.5, fadewhite · `light-sweep` = LightWipe, 0.6, wiperight · `lens-flare` = LensFlare, 0.7, fadewhite · `light-rays` = LightRays, 0.7, fadewhite · `bloom` = BloomDissolve, 0.6, fadewhite · `bokeh` = BokehDissolve, 0.7, hblur · `overexposure` = Overexposure, 0.6, fadewhite |
| texture | `film-strip` = FilmStrip, 0.6, slideup · `slide-projector` = SlideProjector, 0.7, slidedown · `paper-tear` = PaperTear, 0.7, wiperight · `ink` = InkBleed, 0.8, circleopen · `halftone` = Halftone, 0.6, dissolve · `vhs` = VhsTracking, 0.5, pixelize · `glitch` = GlitchMemories, 0.4, fadefast · `reeded-glass` = ReededGlass, 0.6, hblur · `heat-haze` = HeatHaze, 0.7, dissolve · `snapshot` = Snapshot, 0.7, slidedown · `iris` = CircleOpen, 0.6, circleopen |

- [ ] **Step 1: With Satwik's OK, fetch the collection** into an empty scratch folder with `git fetch --depth 1` at the pinned commit. Read each file's licence line: 499 must say MIT, one BSD-2-Clause and one BSD-3-Clause.

- [ ] **Step 2: Write the failing tests** in `tests/test_transitions.py`. `drawn(entry, progress)` is a helper there: it draws two 96×54 pictures (`FROM` a red-to-black ramp, `TO` a blue-to-white one) on a plain `skia.Surface`, with the uniforms in Step 4, and returns an int RGB array.

```python
class TestTheLibrary(unittest.TestCase):
    def test_every_shipped_shader_converts(self):
        for path in (LIBRARY_DIR / "shaders").glob("*.glsl"):
            with self.subTest(path.stem):
                skia.RuntimeEffect.MakeForShader(library.convert(path.read_text(encoding="utf-8")))

    def test_every_checked_style_starts_and_ends_on_the_scenes_themselves(self):
        for name in library.load():
            with self.subTest(name):
                self.assertLess(abs(drawn(library.find(name), 0.0) - FROM).mean(), 1.5)
                self.assertLess(abs(drawn(library.find(name), 1.0) - TO).mean(), 1.5)

    def test_every_checked_style_is_complete(self):
        for name, e in library.load().items():
            with self.subTest(name):
                self.assertIn(e["group"], {"simple", "whip", "zoom", "slide", "light", "texture"})
                self.assertTrue(e["description"] and set(e["tags"]) <= TAGS and e["tags"])
                self.assertIn(e["fallback"], XFADES)          # the 58 names of `ffmpeg -h filter=xfade`, kept in the test
                self.assertIn(e["sound"], {"whoosh", "hit", "riser", "click", "texture", "none"})
                self.assertTrue(0.3 <= e["seconds"] <= 0.8)

    def test_a_parameter_replaces_the_default(self):
        self.assertGreater(drawn(library.find("dip-to-white"), 0.5).mean(), 200)
        self.assertLess(drawn(library.find("dip-to-black"), 0.5).mean(), 55)

    def test_any_file_of_the_collection_goes_by_its_name_and_no_path_does(self):
        self.assertEqual(library.find("Kaleidoscope")["group"], "collection")
        for name in ("NoSuchOne", "../catalog", "shaders/Fade", ""):
            self.assertIsNone(library.find(name))

    def test_a_creators_own_file_joins_the_set_and_may_not_take_a_name(self):
        # PROJECTS_DIR patched to a temporary folder, with mine/transitions/my-wipe.glsl a copy of Fade.glsl
        self.assertEqual(library.load("mine")["my-wipe"]["group"], "own")
        # a crossfade.glsl added beside it
        with self.assertRaisesRegex(TransitionError, "crossfade"):
            library.load("mine")
```

- [ ] **Step 3: Run** `python -m unittest discover -s tests -p "test_transitions.py"`. Expected: an import error for `project.transitions`.

- [ ] **Step 4: Write `library.py` and the library's files.** `convert` does this, in order (it converted 497 of the 501 on 2026-12-24):
  1. Drop lines starting `#if`, `#ifdef`, `#ifndef`, `#else`, `#endif`, `#extension`, `#version` or `#undef`, and `precision …;` lines.
  2. Replace each `#define NAME value` by putting `(value)` wherever `NAME` stands.
  3. Turn a uniform with a default, written `uniform T x; // = v`, `uniform T x /* = v */;` or `uniform T x; /* = v */`, into `const T x = T(v);`, with `params[x]` in place of `v` when given.
  4. Put this before it:

```glsl
uniform shader _from; uniform shader _to; uniform float progress; uniform float ratio; uniform float2 _size;
vec4 getFromColor(vec2 u){ return _from.eval(float2(clamp(u.x,0.,1.),1.-clamp(u.y,0.,1.))*_size); }
vec4 getToColor(vec2 u){ return _to.eval(float2(clamp(u.x,0.,1.),1.-clamp(u.y,0.,1.))*_size); }
```

  5. Put this after it:

```glsl
half4 main(float2 p){ float2 u=p/_size; u.y=1.-u.y; return half4(half3(transition(u).rgb),1); }
```

  Ship every file but six: `DisplacementMap`, `FilmBurn`, `LumaWipe` and `Mosaic` don't convert, and `Slides` and `StereoViewer` don't start on the scene.

- [ ] **Step 5: Run the tests again.** Expected: PASS, in under a minute.

- [ ] **Step 6: Commit** `library/transitions`, `project/transitions`, `tests/test_transitions.py`: "Ship the gl-transitions collection, with a checked set".

---

### Task 2: Drawing one

**Files:**
- Create: `project/transitions/draw.py`, `project/transitions/__main__.py`
- Modify: `requirements.txt` (`glfw>=2.11.1`)
- Test: `tests/test_transitions.py`

**Interfaces:**
- Consumes: `library.convert`, `library.find`.
- Produces:
  - `movie(before: Path, after: Path, entry: dict, size: tuple[int, int], fps: float, count: int, out: Path) -> str | None`: writes the silent clip `out` from two raw RGBA files of `count` frames each. Returns None when the style was drawn, or why it is the fallback.
  - `NO_CARD = "no graphics card"`: that reason, exactly. Once a child has answered it, later calls in this process go straight to the fallback.
  - `SECONDS_ALLOWED = 60`.
- Rules:
  - Frame `k` of `count` is drawn at progress `k / (count - 1)`, so the first frame is the scene before and the last is the scene after.
  - The child is `[sys.executable, "-m", "project.transitions", "draw", job.json]`, run from the repository root. It writes raw RGBA. Exit 0 is done, 3 is no graphics card (`glfw.init`, the hidden window or `skia.GrDirectContext.MakeGL()` failed, or `glfw` could not be imported), and anything else is a failure whose reason is its last line of error text.
  - The child uses `skia.RuntimeEffectBuilder` (`setUniform`, `setChild`, `makeShader`). Passing children to `RuntimeEffect.makeShader` crashed Python on 2026-12-24.
  - The fallback is `xfade=transition=<fallback>:duration=<(count - 1) / fps>:offset=0` over the same two raw files.
  - Both are encoded with `libx264 -crf 12 -preset medium -pix_fmt yuv420p`, first to a `.part.mp4` that then replaces `out`.

- [ ] **Step 1: With Satwik's OK, install `glfw` and check it** reaches the graphics card: a hidden window, `MakeGL()`, and one 1080×1920 frame of WhipPan. If it doesn't, stop and tell Satwik. The other way, tried and working on Windows, is `opengl32` through `ctypes`, with the fallback everywhere else.

- [ ] **Step 2: Write the failing tests.** `sides(count)` writes two raw files of 96×54 plain red and plain blue frames. `frames_of(mp4)` reads a clip back as arrays.

```python
class TestDrawing(unittest.TestCase):
    def test_the_fallback_makes_the_whole_clip(self):
        with mock.patch.object(draw, "_child", return_value=draw.NO_CARD):
            why = draw.movie(*sides(12), library.find("crossfade"), (96, 54), 30, 12, self.out)
        self.assertEqual(why, "no graphics card")
        shown = frames_of(self.out)
        self.assertEqual(len(shown), 12)
        self.assertLess(abs(shown[0] - RED).mean(), 4)
        self.assertLess(abs(shown[-1] - BLUE).mean(), 4)

    def test_a_child_that_never_finishes_is_stopped(self):
        with mock.patch.object(draw, "SECONDS_ALLOWED", 0.01):
            self.assertIn("took longer", draw.movie(*sides(12), library.find("crossfade"), (96, 54), 30, 12, self.out))
        self.assertEqual(len(frames_of(self.out)), 12)

    def test_a_creators_broken_file_falls_back(self):
        broken = dict(library.find("crossfade"), glsl="vec4 transition(vec2 uv) { return nonsense; }")
        self.assertTrue(draw.movie(*sides(12), broken, (96, 54), 30, 12, self.out))
        self.assertEqual(len(frames_of(self.out)), 12)

    def test_the_card_draws_the_style(self):
        why = draw.movie(*sides(12), library.find("crossfade"), (96, 54), 30, 12, self.out)
        if why == draw.NO_CARD:
            self.skipTest("needs a graphics card")
        self.assertIsNone(why)
        shown = frames_of(self.out)
        self.assertEqual(len(shown), 12)
        self.assertLess(abs(shown[0] - RED).mean(), 4)
        self.assertLess(abs(shown[-1] - BLUE).mean(), 4)
```

  `setUp` clears the remembered "no graphics card".

- [ ] **Step 3: Run them.** Expected: FAIL, no module `draw`.
- [ ] **Step 4: Write `draw.py`** and the `draw` command.
- [ ] **Step 5: Run them.** Expected: PASS on this PC with none skipped.
- [ ] **Step 6: Commit:** "Draw a transition on the graphics card, or simply with FFmpeg".

---

### Task 3: The checked set, confirmed by Satwik

**Files:**
- Modify: `project/transitions/__main__.py`, `library/transitions/catalog.json`

**Interfaces:**
- Produces: `python -m project.transitions sheet BEFORE.png AFTER.png [--out DIR]`. It draws every checked style at progress 0.15, 0.35, 0.5, 0.65 and 0.85, by group with its id and description, as `sheet-<group>.png` in `output/transition-preview/`.

- [ ] **Step 1: Write the command**, laid out as `type_library`'s `_sheet` does.
- [ ] **Step 2: Draw the sheets** on two pairs of real frames: one 9:16, one 16:9. Also make a short MP4 per group that plays each style once at its real speed. A whip can't be judged from stills.
- [ ] **Step 3: Send them to Satwik and wait.** The styles he turns down leave the catalog. Their shader files stay, usable by name.
- [ ] **Step 4: Run** `test_transitions.py`. Expected: PASS.
- [ ] **Step 5: Commit:** "Settle the checked transitions".

---

### Task 4: The two sides of a cut

**Files:**
- Create: `project/transitions/clips.py`
- Modify: `project/render.py`, `project/schema/ir.schema.json`, `project/validate.py`
- Test: `tests/test_transitions.py`, `tests/test_validate.py`, and the literal `0.4.0` in `tests/test_validate.py` and `tests/test_type_library.py`

**Interfaces:**
- Consumes: `draw.movie`, `library.find`.
- Produces:
  - `render.raw(ir: dict, first: int, last: int, tracks: list[str], out: Path) -> Path`: frames `first` to `last`, counted from 1, as raw RGBA.
  - IR 0.5.0: track type `transitions`, generator `transition`. A 0.4.0 document becomes 0.5.0 unchanged. A transition clip is `{"generator": "transition", "generator_params": {"style": str}, "timeline_start", "timeline_duration"}`. Its middle is the cut, and it is an even number of frames long.
  - `render_generated(ir: dict, folder: Path, slug: str | None, shots: dict[str, list[float]]) -> list[dict]`: gives every `transition` clip without a source its file, in place. `shots` maps a source to the seconds where it cuts. Returns `[{"at": <cut's second>, "style": str, "why": str | None}]`, `why` being the fallback's reason. When even the fallback fails, the clip is removed from the IR and its `why` starts `"left as a plain cut: "`.

How a side is made, with `cut` the cut's frame and `half` half the clip's frames:

1. Copy the IR with only the main track and `Titles`.
2. **Before:** keep the clips that start before `cut`. Lengthen the one that ends there by up to `half` frames of its own source, stopping one frame short of the source's end or of its next shot cut.
3. **After:** keep the clips that end after `cut`. Start the one that begins there up to `half` frames earlier, stopping at its source's start or its previous shot cut.
4. Take and give source time through `motion.source_after` and `motion.timeline_seconds`, so a ramped clip stays right.
5. Draw frames `cut - half + 1` to `cut + half` with `render.raw`. Where the side has no picture left, repeat its nearest drawn frame.

The clip is kept as `transitions/<digest>.mp4`, or `<digest>-simple.mp4` for a fallback. The digest covers both sides' IRs, `eyes.stamp` of each source, the size, rate and length, the entry with its GLSL, and a version number in `clips.py`. A kept `-simple` one is used again only when there is still no graphics card.

- [ ] **Step 1: Write the failing tests.** They use `test_render`'s `counted` and `plain` sources and patch `draw._child` to return `NO_CARD`, except where noted.

```python
class TestTheSidesOfACut(unittest.TestCase):
    def test_the_scenes_play_on_past_the_cut(self):
        # counted() 0-1 s, then plain(blue); a 10-frame crossfade over the cut at 1 s
        before, after = clips._sides(ir, clip, {})
        self.assertEqual(numbers(before), list(range(25, 35)))     # source frames, from their brightness

    def test_a_source_that_ends_at_the_cut_holds_its_last_frame(self):
        # counted(seconds=1), all of it
        self.assertEqual(numbers(clips._sides(ir, clip, {})[0]), [25, 26, 27, 28, 29, 29, 29, 29, 29, 29])

    def test_a_shot_cut_past_the_scene_is_never_shown(self):
        # the source goes on to 2 s, and its study has a cut at 1.1 s
        self.assertEqual(max(numbers(clips._sides(ir, clip, {source: [1.1]})[0])), 31)    # the new shot starts at frame 33, less the one frame of margin

    def test_the_first_and_last_frames_are_the_scenes_themselves(self):
        # the whole IR drawn with render.frames, with and without the Transitions track, at its first and last frame
        self.assertLess(abs(with_it - without).mean(), 2)

    def test_a_title_scene_is_a_side_too(self):
        # a white card on Titles over a gap in the main track, then plain(blue): the side before is the card, not black

    def test_a_ramped_clip_and_a_pushed_one_go_on_as_they_were(self):
        # speed 2 to the cut: the side's source frames go up by 2; scale keys: the side matches the scene drawn longer

    def test_a_clip_is_kept_and_a_replaced_source_makes_a_new_one(self):
        # a second render_generated calls draw.movie no more; the source written again under its name: once more

    def test_a_kept_simple_one_is_drawn_properly_once_there_is_a_card(self):
        # first draw.movie gives NO_CARD, then None: the clip's source is then <digest>.mp4, and `why` is None

    def test_when_nothing_can_draw_it_the_cut_is_plain(self):
        # draw.movie raises: the clip is gone, the track too when empty, and `why` starts "left as a plain cut"
```

  In `test_validate.py`: a 0.4.0 document validates as 0.5.0 unchanged, and a `transitions` track with a `transition` clip is valid.

- [ ] **Step 2: Run them.** Expected: FAIL, no module `clips`.
- [ ] **Step 3: Write `render.raw`, the schema change and `clips.py`.**
- [ ] **Step 4: Run** `test_transitions`, `test_validate`, `test_render`, `test_type_library` and `test_roundtrip`, in parallel. Expected: PASS.
- [ ] **Step 5: Commit:** "Make a transition from the two scenes beside its cut".

---

### Task 5: Transitions in a build

**Files:**
- Modify: `project/schema/storyboard.schema.json`, `project/produce.py`, `project/look.py`, `project/operations.py`, `project/edit.py`
- Test: `tests/test_produce.py`, `tests/test_look.py`, `tests/test_operations.py`

**Interfaces:**
- Consumes: `library.load`, `library.find`, `library.styled`, `clips.render_generated`.
- Produces:
  - Storyboard: a scene's `transition` `{"style": str, "seconds": 0.1 to 2, optional}`; the board's `transitions` (`all`, `simple`, `none`); `moves` may be empty.
  - `produce.check_storyboard` refuses a style that is neither `cut` nor found by `library.find`: `scene 2 (asset): 'whoosh' is not a transition`.
  - `produce._transitions(board, spans, ir, inputs, heard_across: set[int]) -> tuple[list[dict], list[str]]`: the IR clips, and what is wrong with the rest. `heard_across` holds the scenes whose opening cut falls inside a word heard on camera.
  - `report["transitions"]`: `[{"scene", "at", "seconds", "style", "why"}]`. The run record's `checks` event gets `transitions: {"styled", "simple", "moves", "fallbacks"}`, where `moves` counts scenes with at least one.
  - `operations.move_transitions(before: dict, after: dict) -> dict[str, int]`: `{"moved", "removed"}`.

Rules for `_transitions`:
- It takes scenes 2 on. A scene with no `transition` is a plain cut, and scene 1's is ignored.
- `seconds` is the storyboard's or the style's, at most a third of the shorter scene beside the cut, to an even number of frames. Under 4 frames it is a plain cut, silently.
- These are plain cuts with a problem: a B-roll clip on screen at any moment of the transition; a scene in `heard_across`; and, in a video with an `overlay`, a title or composition on either side.
- In a dry run those problems are refusals, so a thinker fixes them. In a build each is printed as `    ! scene 4: …; a plain cut instead`.

The tracks become `V1`, `B-roll`, `Titles`, `Transitions`, `Overlay`, `Graphics`, `Label n`, `Captions`, `Voice`, `Music`. `Titles` (type `graphics`) takes title and composition scenes, unless there is an overlay.

- [ ] **Step 1: Write the failing tests** in `test_produce.py`.

```python
class TestTransitions(unittest.TestCase):
    def test_a_transition_sits_over_its_cut_and_moves_nothing(self):
        # three 2 s images, scene 2 with whip-left; built with and without it
        self.assertEqual([t["id"] for t in ir["tracks"]], ["V1", "Transitions"])
        clip = ir["tracks"][1]["clips"][0]
        self.assertAlmostEqual(clip["timeline_start"] + clip["timeline_duration"] / 2, 2.0)
        self.assertEqual([t for t in ir["tracks"] if t["id"] != "Transitions"], plain["tracks"])

    def test_a_storyboard_from_before_builds_with_plain_cuts(self):
        # no scene has `transition` or `moves`: no Transitions track, and check_storyboard gives []

    def test_a_short_scene_gets_a_short_one_and_a_very_short_one_a_cut(self):
        # 30 fps: a 0.6 s scene has 6 frames at most; a 0.3 s one, 3 frames, has none

    def test_broll_over_the_cut_a_word_across_it_and_an_overlaid_title_are_plain_cuts(self):
        # each: build_ir(dry=True) raises ProduceError naming the scene; build_ir() has no such clip and prints "a plain cut instead"

    def test_the_video_can_have_simple_ones_only_or_none(self):
        # scene 2 whip-left, scene 3 crossfade: "simple" leaves the crossfade alone, "none" leaves no track

    def test_a_title_scene_is_under_the_transition_and_a_card_over_it(self):
        self.assertEqual([t["id"] for t in ir["tracks"]], ["V1", "Titles", "Transitions", "Graphics"])

    def test_an_image_told_to_hold_still_does(self):
        # "moves": [] calls still_to_clip with zoom=False; no "moves" calls it with the push, as before

    def test_the_build_says_what_it_drew(self):
        # a small 16:9 build with a crossfade: the report's transitions, and the checks event's counts

    def test_a_storyboard_changed_in_the_app_still_builds(self):
        # storyboard_edit.apply: scene 2 moved to 1, one deleted, one added; then build_ir gives valid IR
```

  In `test_look.py`: a dip to black gives no "black" problem, and a transition over a face gives no "graphic" problem. In `test_operations.py`: a transition moves with its cut when an earlier span is removed, goes when either side's edge changes, stays beside a title that didn't move, and `add_graphics` puts a card on `Graphics`, not `Titles`.

- [ ] **Step 2: Run them.** Expected: FAIL.

- [ ] **Step 3: Implement.** Beyond the interfaces above:
  - `_build` runs `clips.render_generated` after compositions, under the step `Making the transitions`, only when there are any. It prints each fallback once by reason, and prints `check_choices`' lines (Task 6) when the board answers any cut. `shots` comes from the studies `inputs` names in `eyes`.
  - `look.check` leaves `transitions` tracks out of its `black` frames, and `where` out of its graphics.
  - `look_at` takes a scene's first frame after its transition ends, or the judge would be shown a blur. `_scene_line` names the transition into the scene.
  - `add_graphics` looks for the track with id `Graphics`.
  - `edit` calls `move_transitions` beside `move_with_cut`, prints its counts, and leaves the `transitions` type out of the "kept their positions" warning.
  - The schema's words for `asset` say an image gets its slow push in only when it has no `moves`.
  - Existing tests that find title scenes on `Graphics` now find them on `Titles`.

- [ ] **Step 4: Run** `test_produce`, `test_look`, `test_operations`, `test_edit`, `test_storyboard_edit`, `test_broll` and `test_app_api`, in parallel. Expected: PASS.

- [ ] **Step 5: Check it in OpenShot too.** Build a four-scene video with a whip, a crossfade and a dip, and draw the frames at each transition's edges with `openshot_frames.py`. They must match Frameflow's own closely enough that no jump shows by eye. Look at the finished MP4 yourself.

- [ ] **Step 6: Commit:** "Put the storyboard's transitions over its cuts".

---

### Task 6: Asking for them

**Files:**
- Modify: `project/produce.py` (`_storyboard_request`, new `check_choices`), `project/app_think.py`, `project/direction.py`, `.claude/skills/produce/SKILL.md`
- Test: `tests/test_produce.py`, `tests/test_app_think.py`, `tests/test_direction.py`

**Interfaces:**
- Produces: `produce.check_choices(board: dict, slug: str | None, signature: str = "") -> list[str]`. `signature` is `direction.json`'s `signature_move`, or empty.
- `app_think.write_storyboard`'s `problems_of` runs it between `check_storyboard` and `check_buildable`.

Its messages, exactly:

| When | Message |
|---|---|
| Scene 2 or later has no `transition` | `scene 3: say how it is cut to: "cut", or a transition` |
| Scene 1 has one | `scene 1: nothing comes before it, so it has no transition` |
| Footage or an asset has no `moves` | `scene 3: say how its camera moves; an empty list holds it still` |
| More styled ones than `max(1, cuts // 4)`, not counting a style named in `signature` | `5 styled transitions in 8 cuts; at most 2, so make the others "cut" or a simple one` |
| More than two different styled ones | `3 kinds of styled transition (whip-left, vhs, bloom); at most 2 in a video` |

A style is named in `signature` when its id, with hyphens as spaces, is in it, whatever the case.

- [ ] **Step 1: Write the failing tests:** one for each row above, with these numbers; a signature of `"A whip left on every outfit change"` allowing five `whip-left` in eight cuts; and a complete board giving `[]`. In `test_app_think.py`, a stand-in thinker's storyboard without `transition` is sent back once and its fixed answer accepted, and the shared storyboard fixtures gain their answers. In `test_direction.py` and `test_produce.py`, neither request says `No zooms, ramps` or `no moves unless the brief asks`, and both name `whip-left`.

- [ ] **Step 2: Run them.** Expected: FAIL.

- [ ] **Step 3: Implement**, with this copy.

  The storyboard request gets a `## Transitions` section after `## Type`: a line for each style in `library.load`, `` - `whip-left` (whip, 0.35 s): <description> (<tags>) ``, and then:

  > Every scene after the first says how it is cut to, in `transition`: `{"style": "cut"}`, or a style with optional `seconds`. A plain cut is right for nearly every cut. A crossfade is for time passing, a dip for a new chapter, a whip or a zoom for a burst of energy, light or texture for a world that has it. At most one cut in four is styled, with at most two kinds in a video. None goes where B-roll plays across the cut or a word is being said over it.

  In its `moves` bullet, "without a direction, no moves unless the brief asks for them" becomes:

  > Every scene showing footage, a clip or an image says its `moves`; an empty list holds it still. A slow push gives a still image or a held shot life, and a punch lands on the word that matters.

  In the direction request, "No zooms, ramps, transitions or sound effects yet." becomes:

  > camera moves (a punch in, a slow push or pull, a speed ramp on a clip nobody talks in); and transitions, by name: <the ids from `library.load`>. No sound effects yet.

  The produce skill's storyboard and build steps say in a line each that every cut and every picture scene is answered, and that a line starting `!` about transitions is fixed in `storyboard.json`.

- [ ] **Step 4: Run** `test_produce`, `test_app_think`, `test_direction`, `test_thinkers` and `test_testset`, in parallel. Expected: PASS.
- [ ] **Step 5: Commit:** "Ask the storyboard for a transition at every cut and a move in every scene".

---

### Task 7: Measuring, and the whole of it

**Files:**
- Modify: `project/testset.py`, `docs/roadmap.md`
- Test: `tests/test_testset.py`

**Interfaces:**
- Consumes: the `checks` event's `transitions`.
- Produces: `counts` gains `styled`, `simple`, `moves` and `fallbacks`, 0 for a run from before. `MEASURES` gains, after "Looks that asked for a fix": "Styled transitions", "Simple transitions", "Scenes with a move", "Transitions drawn simply".

- [ ] **Step 1: Write the failing tests:** a record with the counts shows them in its summary, and one without shows 0.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement**, and bring the roadmap's line on transitions up to date.
- [ ] **Step 4: Run the whole suite**, split by file and in parallel. Expected: PASS, with only the skips there were before.
- [ ] **Step 5: Commit:** "Count transitions and moves in the test set".
- [ ] **Step 6: Ask Satwik for two things.** First, ratings for the ten videos of 2026-12-22, if they still have none: without them "better" can't be shown. Second, an OK for a full test set run, which uses the signed-in Claude and took 45 minutes and 33 requests on 2026-12-22.
- [ ] **Step 7: With that OK, run it** in a Terminal panel tab. Done when every video is made, transitions and moves are used where they help, and Satwik's average rating is higher than before.
