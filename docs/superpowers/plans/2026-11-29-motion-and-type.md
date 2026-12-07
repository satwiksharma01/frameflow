# Motion and type Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A storyboard scene can punch in, push in, pull out or ramp its speed, and its captions can sit small in a corner, each built as OpenShot keyframes the creator can change and that `edit` keeps.

**Architecture:** The moves live in the editor-neutral IR (keyframed `transform.scale`, a new clip `speed`), in source seconds like every IR keyframe; a new `project/motion.py` holds the move vocabulary and the speed arithmetic. `produce.build_ir` turns storyboard moves into IR; `compile_osp` writes OpenShot's `scale_x/y`, `location_x/y` and `time` curves; `parse_osp` and `operations` read and carry them back. Captions get a place and a size through `hyperframes.card_html`.

**Tech Stack:** Python 3.13, unittest, jsonschema, OpenShot 4.0.1 (libopenshot) for the render checks only, HyperFrames for captions.

**Spec:** `docs/superpowers/specs/2026-11-29-motion-and-type-design.md`

## Global Constraints

- Moves: `punch` (`at`, `zoom` 1.15 if absent, optional `until`), `push` and `pull` (`zoom` 1.1 if absent, optional `from`, `to`), `ramp` (`speed`, `from`, `to`). Zoom 1.05–1.5, speed 0.25–4, ramp eases 0.15 s.
- Times in a move are seconds into the scene's own source, or on footage, words said in it, as cards' `when` are.
- A ramp never on footage, never on a clip whose study heard at least `MIN_AUDIBLE_SECONDS` (3.0) of speech; its own sound at `UNDER_NARRATION_DB` (-60).
- A scene's `duration` and narration need stay timeline seconds; a ramp takes more source.
- `caption_style`: `place` one of `low`, `top`, `centre`, `top_left`, `top_right`, `bottom_left`, `bottom_right`; `size` `regular` or `small` (half). In 9:16: nothing in the bottom-right quarter or the top 12%; `bottom_right` refused.
- IR `0.3.0`, migrated from `0.2.0` by changing only the version.
- OpenShot's own conventions (read from its 4.0.1 code): moves under `SCALE_CROP`; a `time` curve's X is project frames from `start` × fps + 1, Y the source frame; on a retimed clip `end` is `start` + its timeline length and every other keyframe's X is in that span.
- CI has no OpenShot, Piper, Pillow or the speech model: tests that render through OpenShot skip without it; the speech model is mocked.
- No commits during the tasks: one commit at the end, at Satwik's word, by path, with no co-author line. Each file keeps its own line endings (check with Python's byte counts; Git Bash grep cannot see CR).
- The repository is public: no personal paths in code, tests or fixtures.

## Review Focus

1. A punch on footage whose scene is cut into several pieces at its pauses: it lands on the piece holding its moment and holds across the joins → Task 5's `test_a_punch_holds_across_the_pauses_cut_inside_its_scene`.
2. `edit` cutting away the part of a clip where a punch began: what is kept still shows the zoom it had at that moment → Task 3's `test_cutting_away_a_punch_s_start_keeps_the_zoom_it_had`.
3. A ramp on a clip too short for the scene: the problem says how many seconds of clip are missing, not a stack trace → Task 4's `test_a_ramp_short_of_clip_says_how_much_is_missing`.
4. A project built before this change opened by `edit`: it migrates and changes → Task 1's `test_a_0_2_0_sidecar_migrates_and_edit_still_reads_it`.
5. A punch's size changed by hand in OpenShot, then `edit` run: the hand's value is kept → Task 3's `test_a_hand_changed_punch_size_survives_edit`.

---

### Task 1: The IR holds moves (0.3.0)

**Files:**
- Create: `project/motion.py`, `tests/test_motion.py`
- Modify: `project/schema/ir.schema.json` (`transform.scale`, clip `speed`, `schema_version` const), `project/validate.py` (`IR_SCHEMA_VERSION`, `_check_ir_version`, `_check_ir_semantics`), every writer of `"schema_version": "0.2.0"` (`grep -rn '"0.2.0"' project tests examples`)
- Test: `tests/test_motion.py`, `tests/test_validate.py`

**Interfaces:**
- Produces, in `project/motion.py`:
  - `ZOOM = (1.05, 1.5)`, `SPEED = (0.25, 4.0)`, `EASE_SECONDS = 0.15`, `PUNCH_ZOOM = 1.15`, `PUSH_ZOOM = 1.1`
  - `timeline_seconds(speed: list[dict] | None, source_in: float, source_out: float) -> float`: how long `source_in..source_out` plays; `speed` is IR keyframes `[{"at": source s, "value": speed, "curve": "linear" | "hold"}]`, linear between points, the first value before the first point and the last after the last; `None` is 1×.
  - `source_after(speed: list[dict] | None, source_in: float, timeline: float) -> float`: the source second reached after playing `timeline` seconds from `source_in` (the inverse).
- Produces, in the IR schema: `transform.scale` is `{"$ref": "#/$defs/offset"}`-shaped (a number or keyframes, `exclusiveMinimum` 0 on values), allowed with `fill`; a clip's optional `speed` is keyframes as above with values in 0.25–4.

- [ ] **Step 1: Write the failing tests**

```python
class SpeedArithmetic(unittest.TestCase):
    def test_no_speed_plays_its_span(self):
        self.assertAlmostEqual(motion.timeline_seconds(None, 2.0, 6.0), 4.0)
    def test_twice_as_fast_plays_in_half(self):
        self.assertAlmostEqual(motion.timeline_seconds([{"at": 0, "value": 2.0, "curve": "hold"}], 2.0, 6.0), 2.0)
    def test_a_linear_ramp_from_1_to_2_over_one_second(self):     # ∫ ds / (1 + s) over 0..1 = ln 2
        keys = [{"at": 0.0, "value": 1.0}, {"at": 1.0, "value": 2.0, "curve": "linear"}]
        self.assertAlmostEqual(motion.timeline_seconds(keys, 0.0, 1.0), math.log(2), places=6)
    def test_source_after_inverts_timeline_seconds(self):
        keys = [{"at": 0.0, "value": 1.0}, {"at": 1.0, "value": 2.0, "curve": "linear"}, {"at": 3.0, "value": 2.0}]
        for t in (0.0, 0.3, 1.7, 2.5):
            self.assertAlmostEqual(motion.timeline_seconds(keys, 0.0, motion.source_after(keys, 0.0, t)), t, places=6)
```

In `tests/test_validate.py`:
- `test_keyframed_scale_and_speed_validate`: an IR clip with `transform: {"fill": true, "scale": [{"at": 1, "value": 1}, {"at": 1.04, "value": 1.15, "curve": "hold"}]}` and `speed: [{"at": 0, "value": 2, "curve": "hold"}]`, `source_in` 0, `source_out` 4, `timeline_duration` 2, passes.
- `test_a_ramped_clip_whose_length_disagrees_with_its_speed_is_refused`: the same with `timeline_duration` 4 raises `ValidationError` naming the clip and "its speed".
- `test_a_0_2_0_ir_migrates_to_0_3_0`: `validate(ir_0_2_0, "ir")` passes and leaves `schema_version` "0.3.0" on the document.
- `test_a_0_2_0_sidecar_migrates_and_edit_still_reads_it` (Review Focus 4): write a 0.2.0 IR as a sidecar beside a compiled project, `parse_osp(path)` returns a 0.3.0 IR equal to it apart from the version.

- [ ] **Step 2: Run, and watch them fail**

Run: `python -m unittest tests.test_motion tests.test_validate -v`
Expected: FAIL (`No module named 'project.motion'`; 0.3.0 unknown).

- [ ] **Step 3: Implement** `project/motion.py` (closed-form integration per linear segment, `hold` segments constant), the schema changes, `IR_SCHEMA_VERSION = "0.3.0"`, a migration in `_check_ir_version` for `found == "0.2.0"` that sets the version and returns (replace its docstring's "nothing to migrate" paragraph), and `_check_ir_semantics` comparing `timeline_duration` with `motion.timeline_seconds(clip.get("speed"), source_in, source_out)` ("does not match the source span at its speed"). Update every `"0.2.0"` writer to the constant.

- [ ] **Step 4: Run the whole suite**

Run: `python -m unittest discover -s tests`
Expected: OK (the existing 830 plus the new ones; skips as before).

### Task 2: OpenShot writes the moves

**Files:**
- Modify: `project/compile_osp.py` (`_framing`, `build_osp`), `project/openshot_template.py` (`location_units`)
- Test: `tests/test_openshot.py`

**Interfaces:**
- Consumes: Task 1's IR shapes and `motion.timeline_seconds`, `motion.source_after`.
- Produces: `location_units(width, height, source_width, source_height, fill=True, size=1.0) -> tuple[float, float]`: at `size`, a filled picture is `size` times bigger, so `2 * frame / (frame + source * cover * size)`.

- [ ] **Step 1: Write the failing tests** (JSON only, no OpenShot)

- `test_a_punch_is_a_held_size_cut`: a filled clip with scale keyframes 1 at 1.0 s and 1.15 at 1.0 s + 1 frame (`hold`) gives `scale_x` and `scale_y` points X = 31 and 32 at 30 fps (source frames from 1), Y 1.0 and 1.15, and `scale` `SCALE_CROP`.
- `test_a_push_is_two_smooth_points`: 1 at 0 s, 1.1 at 4 s gives two points with `CURVES["smooth"]`.
- `test_a_punch_keeps_a_reframed_speaker_centred`: 1920×1080 source in 1080×1920, `position.x` 0.1, punch to 1.2: `location_x` at the punch's point is `0.1 * 1.2 * location_units(1080, 1920, 1920, 1080, True, 1.2)[0]`, and before it `0.1 * location_units(..., 1.0)[0]`; with `position.x` keyframes, every scale point gets a location point at the same X.
- `test_a_2x_clip_writes_openshot_s_time_curve`: `source_in` 2, `source_out` 6, speed 2 (`hold`), 30 fps: `start` 2.0, `end` 4.0, `time` points from (61, 61) to (121, 181), linear.
- `test_a_ramped_clip_s_other_keyframes_sit_in_its_own_span`: the same clip with a fade-in of 0.5 s and a position keyframe at source 4.0 s: the position point's X is the timeline frame where source 4.0 s plays (`round((2 + motion.timeline_seconds(speed, 2, 4)) * 30) + 1` = 91), the fade's points inside 61..121.

- [ ] **Step 2: Run, and watch them fail**

Run: `python -m unittest tests.test_openshot -v`
Expected: the five new tests FAIL; the rest pass.

- [ ] **Step 3: Implement** in `_framing`: scale keyframes as position's are written, `SCALE_CROP` with fill; at every scale point, location recomputed as `offset × size × unit(size)` (offset read at that source time from a number or its keyframes). In `build_osp`: a clip with `speed` gets `time` points at each speed keyframe and every 0.1 s inside a linear segment, X its timeline frame (`start_x` + seconds × fps), Y its source frame; `end = start + timeline_duration`; every other keyframe's X mapped from source frame to the timeline frame where that source second plays.

- [ ] **Step 4: Run the whole suite**

Run: `python -m unittest discover -s tests`
Expected: OK.

### Task 3: `edit` reads them back and keeps them

**Files:**
- Modify: `project/parse_osp.py` (`_framing`, `_parse_clip`, `unsupported_content`), `project/operations.py` (`_store`, `_remove`, `_restore`), `project/compile_mlt.py` (the refused keys, line 89)
- Test: `tests/test_roundtrip.py`, `tests/test_operations.py`

**Interfaces:**
- Consumes: Tasks 1–2.
- Produces: `parse_osp` returns IR with `transform.scale` keyframes and `speed` for what Task 2 writes; `unsupported_content` lists `"a reverse or freeze on <track name>"` and `"a hand-drawn speed curve on <track name>"`.

- [ ] **Step 1: Write the failing tests**

- `test_moves_round_trip`: an IR with a punch, a push on a reframed 9:16 clip and a 2× ramp compiles and parses back equal (keyframe values to 1e-6, times to a frame).
- `test_a_hand_changed_punch_size_survives_edit` (Review Focus 5): change the 1.15 point to 1.3 in the project JSON, parse: the IR's scale point is 1.3.
- `test_reverse_and_freeze_are_reported_not_dropped`: a `time` curve going down, and one flat for 10 frames, each named by `unsupported_content`.
- `test_cutting_a_ramped_clip_keeps_its_speed_on_the_part_kept`: remove source 3–4 s from a 2× clip over 2–6 s: two clips, each `timeline_duration` half its span, `speed` kept.
- `test_cutting_away_a_punch_s_start_keeps_the_zoom_it_had` (Review Focus 2): a punch at source 3.0 s, remove 2.5–3.5 s: the clip from 3.5 s still has its scale keyframes, so OpenShot evaluates 1.15 at its first frame (assert the keyframes are carried and `motion`'s value at 3.5 s is 1.15).
- `test_shotcut_refuses_speed`: `compile_mlt` raises with a message naming speed for a clip with `speed`.

- [ ] **Step 2: Run, and watch them fail**

Run: `python -m unittest tests.test_roundtrip tests.test_operations -v`
Expected: the new tests FAIL.

- [ ] **Step 3: Implement**: `parse_osp` inverts Task 2 (time curve → speed keyframes from its slopes; X back to source seconds through the curve), `unsupported_content` stops reporting what it now reads; `operations._store` sets `timeline_duration` from `motion.timeline_seconds(extra.get("speed"), in, out)`; `compile_mlt` adds `speed` to the keys it refuses.

- [ ] **Step 4: Run the whole suite**

Run: `python -m unittest discover -s tests`
Expected: OK.

### Task 4: The storyboard says moves and caption style

**Files:**
- Modify: `project/schema/storyboard.schema.json` (scene `moves`, top-level `caption_style`), `project/produce.py` (`check_storyboard`, `check_buildable`)
- Test: `tests/test_produce.py`

**Interfaces:**
- Produces: scene `moves`: items `oneOf` the four shapes in Global Constraints (`at`, `until`, `from`, `to` each a number ≥ 0 or a non-empty string); `caption_style: {"place": ..., "size": ...}`, both optional, `additionalProperties: false`.
- Problems, each starting with the scene's label as today (`scene 3 (asset)`), one per broken rule: a move on a title, composition or generated picture; a `ramp` on footage ("a ramp would change the voice"); a `ramp` on a clip whose study heard ≥ 3.0 s of speech (same reason); overlapping zooms; words in a move that are not said in the scene; a ramp short of clip; `caption_style.place` `bottom_right` in a 9:16 video ("the platform's buttons sit there").

- [ ] **Step 1: Write the failing tests**, one per problem above, each asserting its message, plus `test_moves_that_follow_the_rules_pass` and `test_a_ramp_short_of_clip_says_how_much_is_missing` (Review Focus 3): a 2× ramp over a 3 s clip in a 4 s scene → `"scene 1 (asset): the ramp needs 8.0s of the clip from 0.0s, and it has 3.0s"`.

- [ ] **Step 2: Run, and watch them fail**

Run: `python -m unittest tests.test_produce -v`
Expected: the new tests FAIL.

- [ ] **Step 3: Implement**: schema rules in `check_storyboard`; the rules that need the brief or the clip's study (`bottom_right`, speech, clip length at speed, words) in `check_buildable`, reading a clip's study from `folder / entry["eyes"] / eyes.STUDY` and `MIN_AUDIBLE_SECONDS` from `project.editor_agent`.

- [ ] **Step 4: Run the whole suite**

Run: `python -m unittest discover -s tests`
Expected: OK.

### Task 5: The build turns moves into the IR

**Files:**
- Modify: `project/produce.py` (`build_ir`, the asset and footage branches, `_to_beat`'s caller), `project/media.py` (`still_to_clip`), `project/motion.py`
- Test: `tests/test_produce.py`

**Interfaces:**
- Consumes: Tasks 1 and 4.
- Produces: `motion.scale_keys(moves: list[dict], start: float, end: float, fps: float) -> list[dict] | None` (IR scale keyframes for a scene's punches and pushes over source `start..end`; a punch is a `hold` point one frame after a point at its own value; `None` without zoom moves); `motion.speed_keys(ramp: dict) -> list[dict]` (1× until `from` − 0.15, eased linear to `speed` at `from`, held to `to`, eased back to 1× by `to` + 0.15); `still_to_clip(..., zoom: bool = True)`.

- [ ] **Step 1: Write the failing tests** (dry builds, as the existing `build_ir` tests do)

- `test_a_punch_at_words_lands_on_them`: footage scene, punch `at` "the turn": the scale point is at the source second the transcript gives "the turn".
- `test_a_punch_holds_across_the_pauses_cut_inside_its_scene` (Review Focus 1): the scene's two pieces both carry the same scale keyframes.
- `test_a_ramped_clip_keeps_the_scene_s_timeline_length`: a 4 s scene with a 2× ramp over 1–2 s: `timeline_duration` 4.0 and `source_out` = `motion.source_after(speed, start, 4.0)`, its `volume_db` -60.
- `test_the_beat_moves_only_the_part_after_a_ramp`: with beats, the scene's length changes but the ramp's keyframes do not; a ramp reaching the scene's end leaves the cut where it was and the cut is reported as staying put.
- `test_an_image_with_a_push_is_made_still_and_pushed_by_keyframes`: `still_to_clip` called with `zoom=False` and a separate cache key; the clip has scale keyframes 1 → 1.1.
- `test_an_image_without_moves_keeps_its_baked_push`: unchanged call.

- [ ] **Step 2: Run, and watch them fail**

Run: `python -m unittest tests.test_produce -v`
Expected: the new tests FAIL.

- [ ] **Step 3: Implement** in `build_ir`: words to source seconds through the recording's transcript words (`timing["words"]`); `transform.scale` from `motion.scale_keys` on every clip of the scene; for a ramp, the clip's source span from `motion.source_after`, `speed` from `motion.speed_keys`, `volume_db` `UNDER_NARRATION_DB`; `_to_beat` given only the normal-speed tail after the ramp, skipped when the ramp reaches the scene's end; `still_to_clip` gains `zoom` (without it, no `zoompan`).

- [ ] **Step 4: Run the whole suite**

Run: `python -m unittest discover -s tests`
Expected: OK.

### Task 6: Captions placed and sized

**Files:**
- Modify: `project/hyperframes.py` (`card_html`, the caller at line 226), `project/produce.py` (the fixed captions in `build_ir`)
- Test: `tests/test_hyperframes.py`, `tests/test_produce.py`

**Interfaces:**
- Produces: `card_html(..., place: str = "low", size: str = "regular")`; fixed captions carry `generator_params: {"place": ..., "size": ...}` from `caption_style`.

- [ ] **Step 1: Write the failing tests**

- `test_each_place_sets_its_css`: for every place in 1920×1080 and 1080×1920, the page's `place` CSS: margins 6% of the width at the sides; `top_*` and `top` at 12% of the height in 9:16 (4% in 16:9); `low` unchanged from today's string.
- `test_small_is_half_the_type`: `size="small"` gives `font-size` 30 units where regular gives 60, sub and padding halved.
- `test_caption_style_reaches_the_captions`: a dry build with `caption_style` `{"place": "top_left", "size": "small"}` gives those `generator_params` on every scene caption and none on spoken captions or cards.

- [ ] **Step 2: Run, and watch them fail**

Run: `python -m unittest tests.test_hyperframes tests.test_produce -v`
Expected: the new tests FAIL.

- [ ] **Step 3: Implement** the two parameters and pass them through.

- [ ] **Step 4: Run the whole suite**

Run: `python -m unittest discover -s tests`
Expected: OK.

### Task 7: The direction and the request offer the moves

**Files:**
- Modify: `creative/world-format.md` (the Camera line), `project/produce.py` (`_storyboard_request`'s How bullets)
- Test: `tests/test_produce.py`, `tests/test_direction.py`

- [ ] **Step 1: Write the failing tests**

- `test_the_request_offers_moves_with_restraint`: the request names `punch`, `push`, `pull`, `ramp` and `caption_style`, and contains "never the same move on every cut".
- `test_without_a_direction_the_request_holds_moves_back`: without a direction it contains "no moves unless the brief asks for them"; with one, "where the direction's Camera or Signature move asks".
- `test_world_format_lets_camera_name_moves`: `world-format.md` no longer says moves "wait for a later piece".

- [ ] **Step 2: Run, and watch them fail**

Run: `python -m unittest tests.test_produce tests.test_direction -v`
Expected: the new tests FAIL.

- [ ] **Step 3: Implement**. The Camera line becomes: "**Camera** — framing and stillness, and the moves it allows by name: `punch`, `push`, `pull`, `ramp`. The signature move may be one of them." The request gains, after the captions bullet:

  ```
  - A scene over footage or a clip can carry `moves`: a `punch` in at a moment (`at`, words said or seconds, `zoom`, `until`), a slow `push` in or `pull` out (`zoom`, `from`, `to`), and a speed `ramp` (`speed`, `from`, `to`) on a clip nobody talks in. {where} The signature move may repeat; any other is rare, and never the same move on every cut. `caption_style` puts the scenes' own captions where a world sets its type: a `place` and a `size`.
  ```
  with `{where}` "Use them where the direction's Camera or Signature move asks, or where a moment earns it." when a direction is chosen, "No moves unless the brief asks for them." otherwise.

- [ ] **Step 4: Run the whole suite**

Run: `python -m unittest discover -s tests`
Expected: OK.

### Task 8: Checked through OpenShot and on real clips

**Files:**
- Test: `tests/test_openshot.py` (skipped without OpenShot)
- Vault (after the commit, at Satwik's word): a run note and the status

- [ ] **Step 1: Write the render tests**, skipped without libopenshot like the existing render tests

- `test_a_2x_ramp_renders_the_frames_its_curve_names`: a synthetic clip whose frames carry their own number (drawn by FFmpeg), compiled at 2× and rendered: timeline frame n shows source frame 2n − 1 (± 1), and the clip is half as long.
- `test_a_punch_keeps_a_marked_point_where_the_reframe_put_it`: a synthetic 1920×1080 clip with a dot at the window's centre, in 1080×1920 with `position.x` 0.1 and a punch to 1.3: the dot is within 2% of the frame's centre before and after the punch.

- [ ] **Step 2: Run them here**

Run: `python -m unittest tests.test_openshot -v`
Expected: PASS here (OpenShot installed); on CI they skip.

- [ ] **Step 3: The real check.** On scratch copies of run 13's outfit clips, in the scratch project with the care-label world: a storyboard with its label `top_left`, `small`, and a ramp into the turn. Build, look with the eyes' look step, open in OpenShot and confirm the keyframes are there and change by hand. Delete the scratch copies afterwards. Write it up for the vault as the next run after the commit.

- [ ] **Step 4: The whole suite and the app's**

Run: `python -m unittest discover -s tests` then `npm test --prefix app`
Expected: OK; the app's 345 unchanged.
