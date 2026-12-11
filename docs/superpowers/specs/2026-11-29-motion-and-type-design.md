# Motion and type: punch-ins, push-ins, speed ramps and a label in a corner

**Date:** 2026-11-29 · **Status:** design, for Satwik's approval · **Master plan:** step 4.1, part 1 of 2, of `docs/superpowers/plans/2026-11-27-remaining-work.md` (part 2: transitions and sound) · **Comes from:** run 13, the outfit reel given a direction (vault), and the creative engine research, `docs/superpowers/specs/2026-11-22-creative-engine-research.md` §3.2, §3.4, §4 and §5

## Intent

The taste engine gives every video a direction, and the directions already ask for moves Frameflow cannot make. Run 13's care-label world wanted its label "small in a corner, where a tag sits"; the storyboard could not say it, so it listed it instead of imitating it. The research's worked example wants "a speed ramp into the turn, landing on the drop" and notes the engine "cannot ramp or punch yet". A world's Camera section is told to describe framing without moves, because moves "wait for a later piece of Frameflow" (`creative/world-format.md`).

This piece gives the storyboard four moves, and makes each one in OpenShot as keyframes the creator can still change by hand: a **punch-in**, a **push-in** (or pull-out), a **speed ramp**, and a scene caption **placed and sized** like a label. `edit` keeps them when it changes the project.

## Goals

- A scene can carry **moves**, from a short fixed list: `punch`, `push`, `pull`, `ramp`.
- The storyboard can set **where its scene captions sit and how big they are**, so a label can sit small in a corner.
- Each move lands in the OpenShot project as OpenShot's own keyframes: size (`scale_x`, `scale_y`) and position (`location_x`, `location_y`) for punches and pushes, the clip's `time` curve for a ramp. The creator sees them in OpenShot's keyframe editor and can change or remove them.
- `edit` reads them back and keeps them: cutting a scene keeps its moves on their moments.
- The direction can use them: a world's Camera and Signature move may name moves, and the storyboard request offers them under the contract.

## Non-goals

- Transitions, sound effects, and a clip's own sound under the music (decided 2026-11-29: only a clip with talking keeps it, music ducked): part 2 of 4.1.
- Showing or changing moves in the app's storyboard (master plan 2.2 and 2.3). The app keeps them untouched; a change in words can still add or remove them.
- A detector for spent moves (the same move on every cut): master plan 4.3. Here the storyboard request asks for restraint, nothing measures it.
- Refine commands ("make scene 3 punchier"): master plan 4.4.
- Shotcut: its compiler already refuses framing it cannot write (`compile_mlt.py`), and it refuses speed the same way.
- Moves on B-roll cutaways, titles, compositions, cards or captions: moves apply to a scene's own picture only.

## Anti-goals

- A move baked into rendered pixels the creator cannot change in OpenShot.
- A move on every cut that the direction did not ask for ("a slow push-in on every still, and a zoom punch on every sentence" is on the research's list of spent moves).
- A ramp that changes a voice: a ramp on something with talking is refused.
- A punch that pushes the speaker's face out of the frame the reframe kept them in.

## Constraints

- OpenShot 4.0.1, the version installed and patched here. Its own code (`classes/camera_motion.py`, `windows/views/retime.py`, `windows/views/timeline.py`, read for this design) shows how it writes these moves itself:
  - **Push-in:** the clip set to cover the frame (`SCALE_CROP`), `scale_x` and `scale_y` from 1.0 to 1.2 by default, centred, over the clip.
  - **Speed:** a `time` curve whose X is project frames over the clip's own span (from `start` × fps + 1) and whose Y is the source frame shown; `end` is moved so the clip's length on the timeline changes, and **every other keyframe's X is rescaled into that span**. So on a retimed clip, keyframes no longer count source frames.
- The IR's keyframes count **seconds into the source** (`ir.schema.json`, `offset`), so a keyframe stays on its moment when the clip is cut. That stays true for moves; the compiler converts.
- Faces: in 9:16, footage follows the speaker with `location_x` keyframes from `project/reframe.py`; a filled clip's location units depend on its size (`location_units` in `openshot_template.py`), so any change of size must recompute position.
- CI has no OpenShot: every test of a move's keyframes reads the project JSON; tests that render through OpenShot skip without it.
- The repository is public; everything written is in Frameflow's own words.

## Approaches considered

1. **Named moves in the storyboard (chosen).** The storyboard says `punch at "the turn"`; the builder turns it into keyframes; `edit` reads the keyframes back as the same named move. The agent reasons in moves, not numbers, and the direction can name them.
2. **Raw keyframes in the storyboard:** the agent writes curves directly. More freedom, but it writes numbers it cannot see, and `edit` could not tell a punch from noise. Rejected.
3. **Moves rendered into new video files** (as a still's push-in is today, by FFmpeg): looks right, but the creator cannot change it in OpenShot. Rejected: it breaks the promise of an editable project.

How 4.1 is cut (Satwik, 2026-11-29: "Yes, split it"): part 1 is motion and type, part 2 transitions and sound, each with its own design and branch.

## The design

### The moves, in the storyboard

A scene gains an optional `moves` list. Times are **seconds into the scene's own source** (the recording, or the clip), or, on footage with words, **words said** in it, written as they are said there, as cards' `when` already are.

| Move | Fields | What it does |
|---|---|---|
| `punch` | `at`, `zoom` (1.05–1.5, 1.15 if absent), optional `until` | The picture jumps to `zoom` at `at` and holds; at `until` it jumps back. At the scene's end otherwise. |
| `push` | `zoom` (1.05–1.5, 1.1 if absent), optional `from`, `to` | A slow, steady push in from 1 to `zoom`, over the scene unless `from` and `to` say. |
| `pull` | as `push` | The same, from `zoom` back to 1. |
| `ramp` | `speed` (0.25–4), `from`, `to` | The picture plays at `speed` between `from` and `to`, easing in and out over 0.15 s, at normal speed either side. |

Rules the storyboard is checked against when it is read (a problem names the scene and the move, like the other storyboard checks):

- Moves only on a scene whose picture is footage or a video clip; on an image, a `push` or `pull` replaces the slow push-in it gets today (below). Not on titles, compositions or generated pictures.
- A **ramp only where nobody talks**: never on a recording (footage), and never on a clip the eyes' study heard speech in (`study.json`, Silero VAD). The problem says why: a ramp would change the voice.
- At most one zoom at a time: punches and pushes in one scene may not overlap.
- A ramp needs the source to have enough picture for it: a scene at 2× uses twice the seconds of source. Short of it, the problem says how much is missing, as it does for a clip too short for its scene.

**Timing.** A scene's `duration`, and the time its narration needs, stay **timeline seconds**, as everywhere else in the storyboard. A ramp changes how much **source** the scene uses: the source span is whatever, played at its speeds, fills that timeline length, and a clip short of it is a problem that says how many seconds of clip are missing. Narration over a ramped scene takes more of the clip, not more of the timeline. `from` and `to` stay source seconds: the moments in the clip the ramp starts and ends on.

The cut to the next scene still lands on the beat when the music has one, as today: the length the beat asks for is taken from the scene's normal-speed part after the ramp. When the ramp runs to the scene's end, the beat gives way and the cut stays put, reported as today's "the cut after scene N stays put". The builder does not move a ramp's `to` onto a beat: "landing on the drop" is the agent's choice of where `to` sits, made from the music's beats it is given.

**Sound.** A ramped clip's own sound is turned right down for the scene (`UNDER_NARRATION_DB`, as a visual under narration is today), since OpenShot's `time` curve would play it warped. Part 2 decides clip sound for every clip.

Narration, B-roll cutaways, cards and captions over a ramped scene are timed against its timeline length.

**Images.** An image today becomes a clip with a slow push-in baked in by FFmpeg (`media.still_to_clip`). That stays the default. A scene that gives its image a `push` or `pull` gets the still made without the baked zoom, and the move as keyframes instead, so the creator can change it.

### The moves, in OpenShot

- **Punch and push** write `scale_x`, `scale_y`, `location_x`, `location_y` keyframes on the clip, with the clip covering the frame. A punch is a pair of points one frame apart (a cut in size, held); a push is two points with a smooth curve. The zoom is about **the centre of the window the reframe chose** (its `position.x` keyframes in 9:16, the frame's centre otherwise), so the speaker the reframe centred stays centred; position is recomputed for the size at every point, since OpenShot's location units change with size. No face is stored or measured for this: a face near the top of a 9:16 crop can still leave the frame at a large zoom, which the eyes' look step sees in the built video.
- **Ramp** writes the clip's `time` curve the way OpenShot's own retime does: X in project frames over the clip's span, Y the source frame, the clip's `end` set to its timeline length, and every other keyframe of the clip (position, size, fades) placed in that span. The compiler converts from the IR's source seconds.
- In the IR: `transform.scale` takes keyframes as `position` does (`at` in source seconds, a value, a curve), with fill; and a clip gains `speed`, keyframes of speed against source seconds. The schema says each in a line. On a clip with `speed`, `timeline_duration` is its source span played at those speeds, and `validate.py`'s check that the two lengths match ("speed changes are not supported in schema 0.2.0") checks that instead.
- The IR becomes **0.3.0**, with a migration from 0.2.0 that changes only the version (a 0.2.0 IR has no `speed` and no keyframed scale, so it is already a valid 0.3.0 one). Existing projects and their sidecars keep working with `edit`.

### `edit` keeps them

- `parse_osp` reads the size keyframes and the `time` curve back into the IR's `transform.scale` and `speed`. A curve it cannot read as those (a hand-drawn bezier time curve, a reverse, a freeze) is reported by `unsupported_content`, as filters and transitions are today, never dropped.
- `edit`'s operations carry them: cutting a clip keeps the keyframes inside the part kept, as position keyframes are kept today; cutting inside a ramp keeps the ramp's part that remains.
- The storyboard keeps them through changes in words (`storyboard_edit`), so "punch in when I say *turn*" becomes a move.

### Where the scene captions sit

The storyboard gains an optional `caption_style`: `place` and `size`, for every scene's own `caption` (not the spoken captions, cards or titles).

- `place`: `low` (today's, centred low), `top`, `centre`, `top_left`, `top_right`, `bottom_left`, `bottom_right`.
- `size`: `regular` (today's) or `small` (half of it).
- Corners keep clear of a platform's own buttons and text: in a 9:16 video nothing sits in the bottom-right quarter (the like and share buttons) or the top 12% (the app's bar); `bottom_right` in a 9:16 video is refused when the storyboard is read, saying why. Margins otherwise are the card's 6% of the width.
- The label keeps the brand kit's face, colour and plate (`hyperframes.card_html`'s `lower` layout, placed).

### The direction and the request

- `creative/world-format.md`: Camera says framing **and** the moves it allows, by name; the Signature move may be one of them. The line about moves waiting for a later piece goes.
- The storyboard request (`produce.py`) gains one bullet: the moves, their fields, and restraint. Use a move where the direction's Camera or Signature move asks for it, or where a moment earns it; the signature move may repeat, others are rare; never the same move on every cut. Without a direction, no moves unless the brief asks.
- `direction.storyboard_section` already passes the world's Camera and Signature move into the contract; nothing changes there.

## Tests

- Storyboard checks: each rule above refused with its message, and accepted when right (engine tests, no OpenShot).
- The compiler: a punch, a push, a pull and a ramp each give the keyframes above in the project JSON, on 16:9 and on 9:16 with a reframed speaker (the speaker's position held through a punch, checked in numbers).
- Round trip: build, parse, compare the IR; cut a clip with a punch and a ramp through `edit`, and the remaining moves are where they were in the source.
- `unsupported_content` names a reverse and a freeze made in OpenShot.
- A 0.2.0 IR and its sidecar migrate to 0.3.0 and `edit` still changes the project; a ramped clip's lengths are checked against its speeds.
- Caption placement: each place and size in the page's CSS, and the 9:16 refusal.
- With OpenShot here (skipped on CI): a 2× ramp renders, its frames match the source frames the curve names, and the clip's length is half.
- A real check, written up as a run in the vault: the outfit clips built again in the care-label world with its label small in the top-left corner and a ramp into the turn, looked at with the eyes' look step and opened in OpenShot.

## Left to the builder

- The ease curve of a ramp and of a push (OpenShot's bezier or its linear), and the exact frame offsets of a punch.
- How the compiler inverts the time map, and how the beat's length is taken after a ramp, within the rule above.
- The plate's padding and type size for `small`, from the card's own sizes.
- Test names and where each test lives.

## Frameflow's calls, for Satwik to check

- **Moves only where nobody talks for ramps**, refused on recordings and on clips with speech.
- **An image keeps its baked slow push-in by default**; only a scene that gives it a move gets keyframes instead. The alternative, dropping the baked push so stills stay still unless asked, changes every existing video with images.
- **Without a direction, no moves** unless the brief asks for them.
- **Zoom limits 1.05–1.5, speed 0.25–4**, and the 9:16 safe areas (bottom-right quarter, top 12%).
- **Moves not shown in the app yet**: kept untouched, visible in OpenShot and the preview.
- **`caption_style` for the whole storyboard**, not per scene: a label's place is the world's discipline across the video.
- **The zoom is about the reframed window's centre**, with no face track; a lost face is left for the eyes' look step to catch.
- **A ramped scene's length is timeline seconds**; the ramp takes more clip, and the beat moves only the normal-speed part after it.
- **A ramped clip's own sound turned right down** in part 1.
- **The IR goes to 0.3.0**, with a migration that only changes the version.
