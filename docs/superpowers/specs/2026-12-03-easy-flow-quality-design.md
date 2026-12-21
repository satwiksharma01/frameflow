# Creativity and quality for the easy flow: one choice, checked videos, measured runs

**Date:** 2026-12-03 · **Status:** approved by Satwik on 2026-12-19 ("i approve the easy flow spec") · **Master plan:** reshapes steps 2.2, 2.3, 4.2 and 4.3 of `docs/superpowers/plans/2026-11-27-remaining-work.md`, folds in 3.2 and 3.3, and adds a measuring step · **Comes from:** the side chat of 2026-11-27 to 2026-12-03 (Satwik's goal, the flow he approved, his pick on fixes), the creative engine research `docs/superpowers/specs/2026-11-22-creative-engine-research.md` §3.6, §3.7 and §3.9, the Cardboard research `docs/superpowers/specs/2026-11-22-cardboard-research.md`, and the taste engine `docs/superpowers/specs/2026-11-22-taste-engine-design.md`

> **Since phase R (2026-12-07):** Frameflow draws its own frames and keeps its own project. Where this design says OpenShot renders a frame or a fix is a change to the `.osp`, read Frameflow's renderer (`project/render.py`) and a change to the storyboard or the IR, which every export then carries.

## Intent

Satwik's goal, in his words: "make a harness good enough that my app helps people even with less experience create quality level videos, not generic content", and "make the video editing process easy using ai". The model is a part that can be swapped; the harness is the product.

Someone with no editing experience cannot judge a plan's pacing, cannot tell a title sits in the platform's unsafe zone, and cannot say why a video looks like every other video of its kind. So the harness has to carry that judgment: never land on the category default, never fall below the craft floor, catch its own mistakes before the person sees them, and ask the person only what they can answer.

The flow Satwik approved (2026-11-29, "Yes, that's it"):

```
1. Say it        "A 30-second reel for my café's new cold brew"  + drop files
2. Pick a look   [picture] [picture] [picture]
3. Watch         the finished video
4. Change it     in words: "shorter", "less text", "calmer music"
5. Export        MP4
```

This design covers the creativity and quality behind steps 2 and 3, and how Frameflow will know it is getting better. Each part below gets its own spec and plan when it is started, as every master-plan step does; this document fixes their shape, the decisions already made, and the order.

## Goals

- **One choice.** From prompt to finished video, the person makes one choice, a look, unless the plan has a question Frameflow truly cannot guess. The plan and the storyboard can still be opened and changed, but are no longer stops.
- **Look cards that are pictures.** The direction's hand is shown as cards, each with rendered key frames of that look made from the person's own material, and the plan in one line. Picking a card also confirms the plan.
- **No sure problem reaches the person.** Problems Frameflow can measure and fix mechanically are fixed before the video is shown, and each fix is named and can be undone.
- **Opinions stay the person's.** What the model judges (the hook, the rhythm, whether the video keeps to its look) is offered as a one-click suggestion, never applied silently.
- **Craft rules written down.** Satwik's four playbooks become Frameflow's craft floor, read by the storyboard request and the look judge, and each rule that can be measured names its check.
- **Measured runs.** Every run leaves a record, and a fixed set of test prompts shows whether a change made videos better or worse.

## Non-goals

- New moves (punch-ins, ramps, transitions, sound effects, type placement): master plan 4.1, in progress in its own branch. This design uses them once they land.
- MP4 export in the app (step 5 of the flow): master plan phase 6. The flow needs it; this design does not build it.
- Refine commands ("make scene 3 punchier"): master plan 4.4. The suggestions here use the existing change in words.
- A starter library of hand-made worlds for people without a project. The taste engine already digs seven candidates from the audience's culture when no catalog leads; a starter library can come later if the test set shows the candidates are weak.
- Learning from the creator's hand edits (`reconcile.py` already computes them). The run record leaves room for them; reading them is a later step.
- Changing the `produce` skill's stops. The checks, fixes and run record live in the engine, so the skill gets them; the one-choice flow is the app's.

## Anti-goals

- A fix the person cannot see or undo.
- A model's opinion applied without the person's click.
- A video shown with a known sure problem and no word about it.
- A fix loop that runs without end, or a check that blocks the video forever.
- Any measuring data leaving the machine.
- A fix baked into pixels instead of made as a change to the OpenShot project.

## Constraints

- **The harness rule:** the model writes nothing; Frameflow writes requests, checks answers and writes every file (`project/thinkers.py`).
- **Local and free:** everything runs on the person's machine; the thinker is whatever they connected.
- **CI has no OpenShot, Piper or Pillow:** tests that render or speak skip without them; the rest read project JSON.
- **The repository is public:** test material must be Frameflow's own or CC0, nothing personal in a commit, everything in Frameflow's own words.
- **Editable projects:** fixes are changes to the `.osp`, through the existing operations, so OpenShot shows them and `edit` keeps them.
- **The app's UI is designed step by step under Satwik's control** (`impeccable`, shape then craft): the cards screen and the fix note are designed with him, not decided here.
- **No timings are recorded today:** how long a key frame or a rebuild takes is unknown, and it sets how many key frames and fix rounds are affordable.

## Approaches considered

**The flow**

1. **One stop for everyone, at the look cards; plan and storyboard optional (chosen, Satwik 2026-11-29).**
2. A beginner mode in Settings that keeps today's stops for experts. Rejected by Frameflow: a setting nobody asked for, and two flows to keep working.
3. No stop at all: build with the lead direction, offer other looks after. Rejected by Frameflow: every change of look costs a full build, and the choice of look is the cheapest decision to make before building.

**Problems found in the built video**

1. **Fix the sure ones, suggest the rest (chosen, Satwik 2026-12-03).** Measured problems with a mechanical fix are fixed before showing; the model's opinions are one-click suggestions.
2. Fix everything. Rejected: a wrong opinion gets "fixed" unseen, and each round costs a build.
3. Show every finding and let the person decide (master plan 2.3 as written). Rejected for the easy flow: the person cannot judge most findings.

**Key frames** (the first half of master plan 4.3)

1. **The look cards carry the key frames (chosen by Frameflow).** One stop instead of two; the built frames are later compared with the card the person picked.
2. A separate key-frame approval before the build, as 4.3 was written. Rejected: a second stop.

## The design

### 1. Measuring (new; first)

**The run record.** Every video folder gets a record of its run: the thinker and model, a short hash of each request template (so a prompt change shows), each step's start and end time, every answer's fix rounds and the problems in each, the look cards shown and the one picked, re-rolls, the built video's checks, the fixes applied and the suggestions offered. It stays in the folder, on the machine.

**The test set.** About ten prompts that span the five modes (stop, show, persuade, teach, tell) and the common formats (reel, YouTube, pitch, product ad), each with fixed material and a fixed seed, so a run is reproducible. One command runs them all and writes a summary beside the last one: sure problems found and fixed, sure problems left (should be none), suggestions offered, fix rounds, time per step, the look judge's verdict, and a 1 to 5 rating Satwik adds by hand, because code cannot measure taste. It is run by hand before a creativity or quality piece merges, not in CI, since it needs OpenShot and a thinker. The model's answers vary from run to run even with the roll seeded, so the summary compares counts across the set, not one video against another. The videos are short (10 to 30 seconds) to keep a run of the set cheap in time and in the thinker's usage.

**Why first:** without it, no later piece can show it made videos better, and the timings it records size the key frames and fix rounds below.

### 2. Look cards and one choice (master plan 2.2, with the first half of 4.3)

**The flow.** After the prompt, Frameflow writes the plan. If the plan has open questions it truly cannot guess (the brief's `open_questions`), they are asked first, on the same screen; otherwise the person goes straight to the cards. The direction step runs, its hand becomes cards, and the person picks one. The storyboard, the build, the checks and the fixes then run without a stop, and the person next sees the finished video.

**A card** shows the look's name, its thesis in one line, the plan in one line (the brief's length and the card's `story`, as in "30 s, three scenes: the pour, the price, the place"), and key frames: the first frame and the signature moment, rendered through OpenShot's engine in the card's grade and type over the person's own material, picked from the eyes' named moments. The hand's existing parts stay: Frameflow's pick marked, the standard card shown, re-roll as plain, safer or bolder, and pin for a project.

**What a key frame is drawn from.** The storyboard does not exist yet when the cards are shown, so each card in the hand gains what its key frames need: the words on its first frame and where they sit, and which of the eyes' named moments each key frame shows. The model writes them with the rest of the card, Frameflow checks them and renders the frames, and they join the card's contract, so the storyboard keeps them and part 3 can compare the built video with them.

**While it runs:** after the pick, the app's existing build steps show progress until the video is ready.

**A pinned world skips the stop:** a creator with a house style pinned in their project goes from prompt to finished video with no choice at all.

**Another look later:** the video screen can reopen the same hand, so picking another card costs a build but no new roll.

**The plan and storyboard stay open:** the prompt and storyboard screens still show them and still take changes in words; a change rebuilds.

### 3. The checks (the second half of master plan 4.3)

Each problem the checks report is either **sure** (measured, with one mechanical fix) or a **suggestion** (judged, or measured but with a fix that is a matter of taste).

| Problem | How it is found | Kind |
|---|---|---|
| Black frame where the main track is empty | measured (built, `look.py`) | sure |
| Caption or text off screen | measured (built) | sure |
| Text inside the platform's unsafe zone | measured from the drawn text's box (today the model judges it) | sure |
| A title, card or lower third over a face | measured (built) | sure |
| Loudness or true peak out of range | measured (built) | sure |
| Text on screen too briefly to read | measured: words against seconds on screen | sure |
| Text with too little contrast against the frame behind it | measured from the rendered frame | sure |
| The built video strays from the picked card: title place and size, grade | measured against the card's key frames | sure |
| No hook in the first two seconds (no motion and no text on frame one) | measured | suggestion |
| Cut rate outside the mode's range | measured | suggestion |
| Spent moves: the same move on every cut, word captions over no speech, a default caption face, a push-in on every still | measured from the IR | suggestion |
| A scene does not show what the storyboard says; the rhythm drags; the video does not keep to its look | the model's look | suggestion |

### 4. Fix the sure ones (replaces master plan 2.3's "a fix applied only on the creator's OK"; folds in 3.2 and 3.3)

**The loop.** After a build, the checks run. Each sure problem that has a fix is fixed by Frameflow's own code, with no model: text moved inside the safe zone, a graphic moved clear of the face (master plan 3.2), a gap closed, the limiter applied (master plan 3.3), a caption held longer within its scene, a plate drawn behind low-contrast text in the look's own style, a title put back where the card had it. Then the project is rebuilt and checked again, at most two rounds.

**What the person sees** beside the finished video: a short note of each fix ("Moved the title off your face in scene 2"), each one undoable through the app's existing undo. Any sure problem still left after the last round is said plainly, not hidden. Suggestions sit below, each a button that sends its fix through the existing change in words.

**Where a fix lives:** in the storyboard, or in the IR where the storyboard cannot say it, so a later rebuild keeps it and the app's undo covers it.

**Every build is checked:** the first one, one after a change in words, and one after picking another look all go through the checks and the fixes.

**A sure problem without a code fix yet** is shown as a suggestion until one is written.

### 5. The craft playbooks (master plan 4.2)

From Satwik's four playbooks, written in Frameflow's own words into `creative/` as a technique library read on demand: how a hook works, cut rates by mode, safe zones, ducking music under speech, reading time. The storyboard request and the look judge read them; each rule that can be measured names its check in part 3, and its thresholds come from here. Waits on the four playbooks.

## The order

Fitted into the master plan's order (0 → 1 → 2.1 → 4.1 → 4.5.1 → 2.2 and 2.3 → 4.3 → 4.2 → …):

1. **Measuring**, as soon as 4.1 part 1 lands, so 4.1 part 2 and everything after is measured.
2. 4.1 part 2 and 4.5.1, as planned.
3. **Look cards and one choice** (2.2 with 4.3's first half).
4. **The checks** (4.3's second half).
5. **Fix the sure ones** (2.3 reshaped, with 3.2 and 3.3 as its first fixes).
6. **The craft playbooks** (4.2), when the four playbooks are in; their thresholds then tune part 3.

## How we know it worked

- On the test set, a run from prompt to finished video asks for one choice, or one choice and the plan's questions.
- No sure problem reaches the person on the test set; any left is named.
- Every fix is listed and can be undone.
- Each piece's summary on the test set is no worse than the one before it, and Satwik's ratings rise.

## Left to the builder

- How many key frames a card carries (one to three), from the timings the run record measures.
- The fix-round cap (two proposed), from the measured rebuild time.
- Thresholds until the playbooks set them: contrast, reading time, cut rate by mode.
- The run record's file name and fields, and the test set's command.
- Each part's own spec, tests and UI design with Satwik.

## Frameflow's calls, for Satwik to check

- **Measuring goes first**, before the look cards.
- **A beginner mode was not offered:** one flow for everyone, experts open the plan and storyboard when they want.
- **The plan's open questions are asked before the cards**, on the same screen, and only when Frameflow cannot guess; the brief request is told to guess the rest and list its guesses in the plan.
- **Cards carry their first frame's words and place and their moments**, written by the model and kept by the storyboard as part of the contract.
- **Fixes live in the storyboard or the IR**, so rebuilds keep them and undo covers them; every build is checked and fixed, not only the first.
- **The test set is about ten short videos**, compared by counts across the set.
- **A pinned world skips the stop entirely.**
- **"Sure" means measured with one mechanical fix**; the hook, cut rate and spent moves are measured but stay suggestions, because their fixes change the edit's taste.
- **Fixes are Frameflow's code, not the model's**; a sure problem without code yet is shown as a suggestion.
- **At most two fix rounds**, then what is left is named.
- **The test set runs by hand before a merge**, not in CI, with Satwik's 1 to 5 rating as the measure of taste.
- **No starter library of hand-made worlds yet**; the taste engine's candidates serve people without a project until the test set says otherwise.
- **The `produce` skill keeps its stops**, but gets the checks, fixes and run record through the engine.
