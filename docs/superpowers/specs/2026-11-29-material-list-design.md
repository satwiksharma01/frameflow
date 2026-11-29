# The material list: what each file is, moved or taken out, and talking checked when it is added

**Date:** 2026-11-29 · **Status:** design, for Satwik's approval · **Master plan:** step 2.1 of `docs/superpowers/plans/2026-11-27-remaining-work.md` · **Comes from:** run 11, the outfit reel (vault)

## Intent

Satwik's own first reel stopped in the app. Satwik added four phone clips under Recording. Frameflow transcribed each, which takes minutes, then stopped on one with "no usable speech" and blamed the microphone. The clips had no talking; they belonged under Pictures or clips. The list showed only file names, so nothing said which kind each file had gone in as, and a file could not be moved or taken out: the way round was a new video.

This piece lets the creator see what each file is, move a video between Recording and Pictures or clips, take any file out, and learn the moment a recording is added that nobody talks in it.

## Goals

- Each file in the list shows its kind.
- A video moves between **Recording** and **Pictures or clips** with one control; any file is taken out with one control.
- **When a recording is added,** Frameflow checks it for talking with the speech model. With none found, its row says so and offers the move. Nothing moves without the creator (Satwik, 2026-11-27: "when the file is added").
- The material can change **until the storyboard is written**, after a restart too: change it, then write the plan again (Satwik, 2026-11-29: the token-efficient option).
- Writing the plan again redoes only what changed: an unchanged recording keeps its transcript, an unchanged clip its study and the agent's description of it.
- Outside the app too, a recording with no talking is refused in seconds, before transcription.

## Non-goals

- Sorting files by itself (a single "+ Video" that decides): rejected by Satwik.
- Changing the material once the storyboard is written: that is the storyboard's job.
- Checking pictures, music, scripts or looks; reordering files; drag and drop.
- The direction step and the eyes in the app (master plan 2.2 and 2.3).

## Anti-goals

- A file moved, or taken out, without the creator doing it.
- Adding a file, or writing the plan, held up while a check runs.
- A model or an agent spending tokens on the check: it is the local speech model only.

## Constraints

- The repository is public; the engine never calls a model to think. The speech model is Silero VAD (MIT, 2.3 MB), already in the engine (`project/vad.py`), pinned and hash-checked, kept in the git-ignored `models/`.
- The app talks to the engine through `project/app_api.py`: requests are answered in order, except pictures, which run on two threads of their own so they never hold up a change.
- The app's look is the Swiss identity manual direction (repo `.impeccable/surfaces/app.md`, this PC only). UI is shaped step by step under Satwik's control: nothing is saved or built until Satwik confirms how it looks.
- Every engine test runs on CI without the speech model (it is mocked); the app's tests run with Vitest; each file keeps its line endings.

## Approaches considered

- **Where the check runs.**
  1. **The engine checks, when the app asks (chosen).** One new engine call runs the speech model the engine already has. No second copy of the model, no new dependency.
  2. The app's own code checks, with a Node build of ONNX Runtime: a second copy of the same logic and a new dependency, for nothing the engine cannot do. Rejected.
- **When the check runs** (Satwik): when the file is added (chosen); sorted automatically (rejected: it can misjudge, and it takes the decision from the creator); only when the plan is written (rejected: the minutes of transcription come first).
- **How long the material can change** (Satwik): until the storyboard is written (chosen: a change in the same video keeps what was already described, so it costs fewer tokens than a new video); only before the first plan (rejected).

## The design

### The list

Grouped by kind, each group under its own name, each file a row. A sketch, before Satwik shapes the look:

```
02  YOUR MATERIAL
[+ Recording] [+ Pictures or clips] [+ Music] [+ Script] [+ Look]

RECORDING
  talk.mp4                                                    ×
  VID-20260830-WA0021.mp4      Listening…                      ×
  VID-20260830-WA0025.mp4      No talking   Move to Pictures or clips   ×
PICTURES OR CLIPS
  desk.png                                                    ×
  walk.mp4                     Move to Recording               ×
MUSIC
  NOBLE.mp3                                                   ×
```

- **Kinds:** Recording, Pictures or clips, Music, Script, Look, in the order of the buttons. An empty kind shows no heading. With nothing added, the list keeps today's line: "Nothing added. Frameflow makes it from titles, graphics and a voiceover."
- **Take out (×):** on every row, named for the file for screen readers ("Take out talk.mp4").
- **Move:** only on video rows (`.mp4 .mov .webm .mkv`), between Recording and Pictures or clips. A picture never offers it. A moved file keeps its place at the end of its new kind.
- **Talking**, on Recording rows only:
  - **Listening…** while the check runs;
  - **No talking** when the speech model found less than the speech check's own minimum (the engine's `MIN_AUDIBLE_SECONDS`), with the move beside it;
  - nothing when talking was found, or when the check could not run.
- **Read-only** once the storyboard is written, as today; the rows then show no controls.

### The check

- A new engine call, `speech(path)`, answers `{"seconds": <speech found>, "talking": <at least the minimum>, "measured": true}`, or `{"measured": false}` when the model is missing and cannot be fetched.
- The first time it is needed, the engine fetches the model (`vad.install`) and the app says once: "Getting the speech model, 2.3 MB". Offline, the check is skipped and the list says nothing; the plan still refuses a recording with no talking, as now.
- Checks run on a thread of their own in the engine, one at a time, like pictures, so changes and thumbnails are never held up. A file taken out or moved while its check runs simply ignores the answer.
- The answer is kept for this run of the app only. A video opened again shows its prepared material without "No talking" labels: a recording with none would have stopped the plan.

### Changing the material until the storyboard

- Today a video opened again after a restart shows its material read-only. It becomes editable until the storyboard is written; once written, read-only as now.
- Changing anything (adding, moving, taking out) shows **Write the plan again from this**, as today's button already does after a plan or a failure.
- **What the app needs back:** today `describe` gives the material by file name only (`app_api._given`), and the script as true or false. It also gives each file's full path: a recording's original (its stamp's path), and each picture, clip, song and look. The app then sends the kept files with the new ones.
- **The script** is kept as text, not as a file: after a restart its row can be taken out but not moved, and kept as it is, the plan is written from the prepared text.
- **A recording whose original is gone** since it was prepared (Frameflow keeps its own copy) stays as prepared: its row can be taken out, not moved.
- The engine prepares again only what changed:
  - **A recording** whose stamp (path, size, modification time) is unchanged keeps its transcript, timing and speech: `produce.prepare` reads the previous `inputs.json` before writing the new one, and for a recording listed there with the same stamp and its `footage/<name>/` transcript and timing still present, reuses them instead of transcribing again.
  - **A clip** keeps its study and its moments, as the eyes already do for an unchanged file.
  - A file taken out leaves its old folders behind, harmless; nothing reads them.

### Refused in seconds outside the app

`first_cut.prepare` runs the speech model before transcription, on the frame-rate-normalised copy: with the model installed and less than the minimum of speech, it stops at once with the existing message ("If this clip has no talking, add it as a picture or clip, not as a recording"). Transcription follows only for a recording with talking, and the existing checks after it stay.

## Tests

- **Engine:** `speech()` with the model mocked: talking, none, and the model missing (`measured: false`); a recording with no talking is refused before transcription is called; `produce.prepare` reuses an unchanged recording's transcript (transcription not called) and transcribes a changed one.
- **Engine, the app's view:** `describe` gives each kind's full paths; the script stays text.
- **App:** each kind's heading and rows; take out; move a video both ways, never a picture; "Listening…", then "No talking" with the move, then nothing once moved; a check's late answer for a file taken out is ignored; a prepared video without a storyboard is editable after a restart, sends its kept files' paths with the new ones, and is read-only with a storyboard; a recording whose original is gone can be taken out, not moved.

## Left to the builder

The exact wording and look of the rows, the controls and the model line, which Satwik shapes and confirms first through `impeccable`; the names of new functions beyond `speech`; how the app keeps a check's answer for a file.

## Frameflow's calls, for Satwik to check

- The list grouped by kind, each with a heading, rather than a kind label on each row.
- The model fetched on first need, with a one-line note, rather than a setting.
- "No talking" shown only while the app runs, not stored with the video.
- The check runs on recordings only, not on clips added under Pictures or clips.
